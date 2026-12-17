"""Admin-provisioned intranet app profile; the application never mutates it."""
from dataclasses import dataclass
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import stat

from .ipc import UnixReleaseClient
from .manifest import UpdateError, digest, strict_object

SAFE_ASSET = re.compile(r"/pivot2/(assets/[A-Za-z0-9_.-]+\.m?js)")
UPDATE_ROOTS = ("pivot_app", "pivot_ai", "pivot_ledger", "pivot_loop", "pivot_tools", "pivot_im")
UNIT_NAME = "pivot2-v1.service"


@dataclass(frozen=True)
class Profile:
    installation: str
    app_base: Path
    release_root: Path
    controller_uid: int
    app_uid: int
    sharing_gid: int
    public_origin: str
    stable_origin: str | None
    raw_key: bytes | None
    base_digest: str
    ca_file: Path | None
    db_description: Path
    source: str = "https-origin-v1"
    gh: Path | None = None
    gh_sha256: str | None = None
    trusted_root: Path | None = None
    trusted_root_sha256: str | None = None

    @property
    def gate(self):
        return self.release_root / "admission.json"

    @property
    def ctl(self):
        return self.release_root / "rpc" / "release.sock"

    @property
    def owner_socket(self):
        return Path("/run/pivot2-v1/owner.sock")


def approved_profile(path, expected):
    """Independent administrative path and digest, never a Web setting."""
    path = Path(path)
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise UpdateError("release profile path not approved")
    for parent in path.parents:
        info = parent.stat()
        if info.st_uid != 0 or info.st_mode & 0o022:
            raise UpdateError("release profile location is not administered")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022 or info.st_uid != 0
                or info.st_nlink != 1 or not 0 < info.st_size <= 8192):
            raise UpdateError("release profile is not administered")
        raw = os.read(fd, 8193)
    finally:
        os.close(fd)
    if hashlib.sha256(raw).hexdigest() != digest(expected):
        raise UpdateError("release profile identity changed")
    return _decode_profile(raw)


# Only these local facts may be included by the offline provisioning tool.
HOST_FIELDS = frozenset({
    "installation", "app_base", "release_root", "controller_uid", "app_uid", "sharing_gid",
    "public_origin", "base_digest", "db_description",
})
GITHUB_SOURCE = "github-official-v1"
NATIVE_SOURCE = "github-immutable-v1"


def _decode_profile(raw):
    """Validate the format only. A service must call approved_profile, never this directly."""
    try:
        cfg = json.loads(raw, object_pairs_hook=strict_object)
        if not isinstance(cfg, dict) or type(cfg.get("v")) is not int:
            raise UpdateError("bad release profile")
        fields = {"v", "raw_key"} | HOST_FIELDS
        if cfg["v"] == 1 and cfg.keys() == fields | {"stable_origin", "ca_file"}:
            pass  # Exact existing contract. HTTPS origin and CA checks remain in HttpsSource.
        elif (cfg["v"] == 2 and cfg.keys() == fields | {"source"} and cfg["source"] == GITHUB_SOURCE) or (
                cfg["v"] == 3 and cfg.keys() == HOST_FIELDS | {
                    "v", "source", "gh", "gh_sha256", "trusted_root", "trusted_root_sha256"}
                and cfg["source"] == NATIVE_SOURCE):
            from pivot_cloud.auth import authority
            authority(cfg["public_origin"], scheme="http")
            cfg.update(stable_origin=None, ca_file=None)
            if cfg["source"] == NATIVE_SOURCE:
                cfg["raw_key"] = None
                for name in ("gh", "trusted_root"):
                    cfg[name] = Path(cfg[name])
                    if not cfg[name].is_absolute() or ".." in cfg[name].parts or digest(
                            cfg[name + "_sha256"]) == "0" * 64:
                        raise UpdateError("invalid native verifier policy")
            if (cfg["raw_key"] == "0" * 64 or ".." in Path(cfg["db_description"]).parts
                    or any(not Path(cfg[name]).is_dir() for name in ("app_base", "release_root"))):
                raise UpdateError("bad managed GitHub profile")
        else:
            raise UpdateError("bad release profile")
        del cfg["v"]
        for key in ("controller_uid", "app_uid", "sharing_gid"):
            if type(cfg[key]) is not int or not 0 < cfg[key] < 2**31:
                raise UpdateError("invalid managed release identity")
        if cfg["controller_uid"] == cfg["app_uid"] or not re.fullmatch(r"[a-f0-9]{32}", cfg["installation"]):
            raise UpdateError("application and update controller must be separate")
        for name in ("app_base", "release_root", "db_description", "ca_file"):
            if name == "ca_file" and cfg[name] is None:
                continue
            cfg[name] = Path(cfg[name])
            if not cfg[name].is_absolute() or (name != "db_description" and cfg[name].resolve(strict=True) != cfg[name]):
                raise UpdateError("unexpected managed directory")
        if cfg.get("source") != NATIVE_SOURCE:
            cfg["raw_key"] = bytes.fromhex(digest(cfg["raw_key"]))
        digest(cfg["base_digest"])
        return Profile(**cfg)
    except (TypeError, ValueError, AttributeError, RecursionError, OSError) as error:
        raise UpdateError("bad release profile") from error


def release_source(profile: Profile, *, now):
    """This choice is made once by the protected controller, never by the browser."""
    if profile.source == NATIVE_SOURCE:
        if profile.raw_key is not None or profile.stable_origin is not None or profile.ca_file is not None:
            raise UpdateError("mixed native release source")
        from .github_native import NativeSource
        return NativeSource(profile, now=now)
    if any(v is not None for v in (profile.gh, profile.gh_sha256, profile.trusted_root, profile.trusted_root_sha256)):
        raise UpdateError("mixed legacy release source")
    if profile.source == "https-origin-v1" and profile.stable_origin:
        from .artifact import HttpsSource
        return HttpsSource(profile.stable_origin, ca_file=profile.ca_file)
    if profile.source == GITHUB_SOURCE and profile.stable_origin is None and profile.ca_file is None:
        from .github_source import GitHubSource
        return GitHubSource(public_key=profile.raw_key, now=now)
    raise UpdateError("unapproved release source")


class Entry(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts = set()

    def handle_starttag(self, kind, attrs):
        if kind == "script":
            parsed = dict(attrs)
            if parsed.get("type") == "module":
                path = SAFE_ASSET.fullmatch(parsed.get("src", ""))
                if not path:
                    raise UpdateError("unexpected release Web entry")
                self.scripts.add(path[1])


def check_web_slot(root, build_id, signed_files=None):
    """Check the compiled entry actually referenced by the selected HTML.
    During staging both index and every startup script must have the signed bytes.
    """
    if not re.fullmatch(r"[0-9a-f]{40}", build_id):
        raise UpdateError("invalid compiled Web identity")
    dist = root / "frontend/dist"
    entry = Entry()
    with (dist / "index.html").open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise UpdateError("release Web entry too large")
    if signed_files is not None and hashlib.sha256(raw).hexdigest() != signed_files.get("frontend/dist/index.html"):
        raise UpdateError("release Web entry contents are not signed")
    entry.feed(raw.decode("utf-8"))
    entry.close()
    if not entry.scripts or len(entry.scripts) > 16:
        raise UpdateError("release Web entry not proven")
    compiled = False
    for name in sorted(entry.scripts):
        path = dist / name
        if (path.resolve(strict=True) != path or not path.is_file()
                or path.stat().st_size > 64 * 1024 * 1024):
            raise UpdateError("invalid release Web startup script")
        data = path.read_bytes()
        if signed_files is not None and hashlib.sha256(data).hexdigest() != signed_files.get("frontend/dist/" + name):
            raise UpdateError("release Web startup script contents are not signed")
        compiled |= b"pivotBuild" in data and build_id.encode() in data
    if not compiled:
        raise UpdateError("compiled build identity is absent from the actual startup script")


def app_slot(profile, installation):
    from .fence import WriteFence, read_admission
    if os.geteuid() != profile.app_uid or installation != profile.installation:
        raise UpdateError("managed application UID or installation mismatch")
    admission = read_admission(profile.gate, profile.controller_uid)
    if admission.install_id != installation:
        raise UpdateError("wrong release admission instance")
    expected = "releases/" + admission.build_id
    if os.readlink(profile.release_root / "current") != expected:
        raise UpdateError("picked release is not the admitted one")
    root = profile.release_root / expected
    if root.resolve(strict=True) != root or root.stat().st_uid != profile.controller_uid or root.stat().st_mode & 0o022:
        raise UpdateError("managed release slot is writable or displaced")
    for name in UPDATE_ROOTS:
        path = root / name / "__init__.py"
        if not path.is_file():
            raise UpdateError("incomplete release slot; no fallback to older product code")
    check_web_slot(root, admission.build_id)
    return root, WriteFence(profile.gate, profile.controller_uid, admission), UnixReleaseClient(
        profile.ctl, profile.controller_uid
    )
