"""Fetch the signed stable build into an inactive Linux directory; never activate it.

Run with python -m tools.stage_release. The caller supplies the independently
provisioned public key, never a key downloaded alongside the update. Requires
cryptography for Ed25519. No service or database is touched by this module.
"""

import argparse
import base64
import hashlib
import http.client
import json
import os
import platform
import re
import shutil
import stat
import tarfile
import tempfile
import time
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from tools.check_release_publication import (
    LIMIT, REPO, REPO_ID, Mismatch, check, invalid_constant, unique_object,
)

CHANNEL = f"/{REPO}/refs/heads/release-channel/stable/feed.json"
API = f"/repos/{REPO}"
CDN = "release-assets.githubusercontent.com"
MAX_FEED = 512 * 1024
MAX_ARCHIVE = 512 * 1024 * 1024
CHUNK = 65536
SIDECARS = {
    "compatibility_b64": ("pivot_app/release_compat.json", 32768),
    "foundation_b64": ("pivot_app/release_base.json", 32768),
    "notes_b64": ("pivot_app/release_notes.json", 16384),
}
FIELDS = set("""
    v version channel build_id sequence schema os arch worker_protocol updater_protocol
    published_at expires_at archive_size archive_sha256 files
""".split())
ROOTS = ("pivot_ai/", "pivot_app/", "pivot_im/", "pivot_ledger/", "pivot_loop/",
         "pivot_tools/", "frontend/dist/", "plugins/")
HEX = re.compile("[a-f0-9]{64}")


def require(ok, reason):
    if not ok:
        raise Mismatch(reason)


def positive(n, limit=2**53 - 1):
    return type(n) is int and 0 < n <= limit


def version(value):
    require(isinstance(value, str) and
            re.fullmatch(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", value),
            "Invalid stable version")
    return tuple(map(int, value.split(".")))


def canonical(raw):
    doc = json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_constant)
    require(type(doc) is dict and
            json.dumps(doc, sort_keys=True, separators=(",", ":")).encode("ascii") == raw,
            "Expected a canonical JSON object")
    return doc


def unpack(field, limit):
    require(type(field) is str, "Missing release field")
    data = base64.b64decode(field, validate=True)
    require(0 < len(data) <= limit and base64.b64encode(data).decode() == field,
            "Invalid encoded release field")
    return data


def valid_now(manifest):
    def timestamp(s):
        require(type(s) is str and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", s),
            "Invalid release date")
        return datetime.fromisoformat(s)

    start, end = map(timestamp, (manifest["published_at"], manifest["expires_at"]))
    require(start <= datetime.now(timezone.utc) < end and end - start <= timedelta(days=30),
            "Release is not current")


def _authenticate(data, public_key):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    require(0 < len(data) <= MAX_FEED, "Invalid channel size")
    feed = canonical(data)
    require(feed.keys() == {"v", "manifest_b64", "signature_b64", *SIDECARS}
            and positive(feed["v"], 1), "Unsupported channel envelope")
    raw = unpack(feed["manifest_b64"], 262144)
    signature = unpack(feed["signature_b64"], 64)
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(signature, raw)
    except (InvalidSignature, ValueError):
        raise Mismatch("Release signature failed") from None
    m = canonical(raw)
    require(m.keys() == FIELDS and positive(m["v"], 1) and positive(m["updater_protocol"], 1)
            and (m["channel"], m["os"], m["arch"]) == ("stable", "linux", "amd64")
            and positive(m["sequence"]) and positive(m["worker_protocol"])
            and positive(m["archive_size"], MAX_ARCHIVE)
            and type(m["archive_sha256"]) is str and HEX.fullmatch(m["archive_sha256"])
            and type(m["build_id"]) is str and re.fullmatch("[a-f0-9]{40}", m["build_id"])
            and type(m["schema"]) is str and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}", m["schema"]),
            "Unsupported stable build")
    version(m["version"])
    files = m["files"]
    require(type(files) is dict and len(files) <= 4000 and
            {"pivot_app/main.py", "frontend/dist/index.html"} <= files.keys(), "Incomplete file table")
    for name, digest in files.items():
        require(name.startswith(ROOTS) and len(name) <= 320 and
                all(re.fullmatch("[A-Za-z0-9_][A-Za-z0-9_.-]{0,159}", p) for p in name.split("/"))
                and type(digest) is str and HEX.fullmatch(digest), "Invalid file table entry")
    for field, (path, cap) in SIDECARS.items():
        require(hashlib.sha256(unpack(feed[field], cap)).hexdigest() == files.get(path),
                "Release details do not match the signature")
    return m


def verify_feed(data, public_key):
    manifest = _authenticate(data, public_key)
    valid_now(manifest)
    return manifest


@contextmanager
def response(host, path):
    # Direct HTTPS only. No environment credentials, automatic redirects or proxies.
    with closing(http.client.HTTPSConnection(host, timeout=25)) as conn:
        conn.request("GET", path, headers={"User-Agent": "Pivot-stable", "Accept-Encoding": "identity"})
        with conn.getresponse() as stream:
            yield stream


def chunks(stream, cap, *, exact=False):
    require(stream.status == 200 and not stream.headers.get_all("Content-Encoding"),
            "Expected an uncompressed HTTP response")
    sizes = stream.headers.get_all("Content-Length", [])
    transfers = stream.headers.get_all("Transfer-Encoding", [])
    require((not transfers or (not sizes and transfers == ["chunked"])) and len(sizes) <= 1,
            "Ambiguous response length")
    expected = None
    if sizes:
        require(re.fullmatch("[0-9]{1,10}", sizes[0]), "Invalid response length")
        expected = int(sizes[0])
        require(0 < expected <= cap, "Response outside size limit")
    require(not exact or expected == cap, "Unexpected download size")
    end = time.monotonic() + 300
    n = 0
    while True:
        data = stream.read1(min(CHUNK, cap - n + 1))
        n += len(data)
        require(n <= cap and time.monotonic() <= end, "Transfer exceeded limit")
        if not data:
            break
        yield data
    require(n and (expected is None or n == expected), "Short response")


def api(route):
    with response("api.github.com", API + route) as stream:
        return json.loads(b"".join(chunks(stream, LIMIT)), object_pairs_hook=unique_object,
                          parse_constant=invalid_constant)


def cdn_path(headers):
    links = headers.get_all("Location", [])
    require(len(links) == 1 and len(links[0]) <= 16384 and
            re.fullmatch(r"[\x21-\x7e]+", links[0]) and "#" not in links[0]
            and "\\" not in links[0], "Invalid asset redirect")
    url = urlsplit(links[0])
    require(url.scheme == "https" and url.netloc == CDN and
            re.fullmatch(rf"/github-production-release-asset/{REPO_ID}/[a-zA-Z0-9_-]{{1,128}}", url.path),
            "Unexpected asset host or repository")
    return url.path + ("?" + url.query if url.query else "")


def release_asset(m):
    tag = "v" + m["version"]
    name = m["archive_sha256"] + ".tar"
    repo, release = api(""), api("/releases/tags/" + tag)
    check(repo, release, tag, [name])
    asset = next(a for a in release["assets"] if a["name"] == name)
    size = m["archive_size"]
    require(asset["size"] == size and asset["digest"] == "sha256:" + m["archive_sha256"],
            "Asset metadata differs from the signed manifest")

    return f"/{REPO}/releases/download/{tag}/{name}"


def download(m, output, progress):
    path = release_asset(m)
    size = m["archive_size"]

    def receive(stream):
        digest = hashlib.sha256()
        for piece in chunks(stream, size, exact=True):
            output.write(piece)
            digest.update(piece)
            if progress:
                progress(output.tell(), size)
        require(digest.hexdigest() == m["archive_sha256"], "Release digest failed")

    with response("github.com", path) as stream:
        if stream.status == 200:
            return receive(stream)
        require(stream.status == 302, "Release asset unavailable")
        path = cdn_path(stream.headers)
    with response(CDN, path) as stream:
        receive(stream)


def extract(archive, target, files):
    """Accept only ordinary uncompressed USTAR records, not tar extensions."""
    pending = dict(files)
    archive.seek(0)
    target.mkdir(mode=0o700)
    while True:
        block = archive.read(512)
        require(len(block) == 512, "Truncated tar header")
        if not any(block):
            require(not pending and archive.read(512) == bytes(512), "Incomplete file set")
            while tail := archive.read(CHUNK):
                require(not any(tail) and len(tail) % 512 == 0, "Unexpected trailing records")
            return
        require(block[257:263] == b"ustar\0" and block[156:157] == b"0", "Expected a regular USTAR file")
        item = tarfile.TarInfo.frombuf(block, "ascii", "strict")
        expected = pending.pop(item.name, None)
        require(expected and not item.linkname and 0 <= item.size <= MAX_ARCHIVE,
                "Unexpected archive entry")
        path = target / item.name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        digest = hashlib.sha256()
        with path.open("xb") as file:
            left = item.size
            while left:
                data = archive.read(min(left, CHUNK))
                require(data, "Truncated file")
                file.write(data)
                digest.update(data)
                left -= len(data)
        require(digest.hexdigest() == expected, "Extracted file digest failed")
        pad = -item.size % 512
        require(archive.read(pad) == bytes(pad), "Unexpected tar padding")


def private_root(root):
    # Reject aliases and ancestors where a different user may replace our path.
    root = Path(root).absolute()
    for path in (*reversed(root.parents), root):
        info = path.lstat()
        require(path.name != ".." and stat.S_ISDIR(info.st_mode)
                and info.st_uid in (0, os.getuid())
                and (not info.st_mode & 0o022 or info.st_mode & stat.S_ISVTX),
                "Untrusted staging path")
    require(info.st_uid == os.getuid() and not info.st_mode & 0o077,
            "Use an existing, private, owner-only directory")
    return root


def discover(public_key, current_version, current_sequence, current_build_id):
    """Read the signed channel without downloading the release asset."""
    require(type(public_key) is bytes and len(public_key) == 32 and any(public_key),
            "Invalid release public key")
    identity = (current_version, current_sequence, current_build_id)
    require(all(v is None for v in identity) or all(v is not None for v in identity),
            "Incomplete installed identity")
    if current_version is not None:
        require(type(current_build_id) is str and re.fullmatch("[0-9a-f]{40}", current_build_id),
                "Invalid installed build")
        installed = version(current_version)
        require(positive(current_sequence), "Invalid installed sequence")
    with response("raw.githubusercontent.com", CHANNEL) as stream:
        raw = b"".join(chunks(stream, MAX_FEED))
    m = verify_feed(raw, public_key)
    if current_version is not None:
        if (m["version"], m["sequence"], m["build_id"]) == identity:
            return raw, m, False
        require(version(m["version"]) > installed and m["sequence"] > current_sequence,
                "Refusing a downgrade or conflicting build")
    return raw, m, True


def stage(root, public_key, *, current_version=None, current_sequence=None,
          current_build_id=None, progress=None):
    """Return fresh build metadata, or None if already current. Never switch slots."""
    require(platform.system() == "Linux" and platform.machine() in ("x86_64", "amd64"),
            "Expected Linux x86_64")
    root = private_root(root)
    raw, m, newer = discover(public_key, current_version, current_sequence, current_build_id)
    if not newer:
        return None
    directory = Path(tempfile.mkdtemp(prefix=".staging-", dir=root))
    try:
        with tempfile.TemporaryFile(dir=directory) as archive:
            download(m, archive, progress)
            extract(archive, directory / "payload", m["files"])
        (directory / "feed.json").write_bytes(raw)
        (directory / "feed.json").chmod(0o600)
        valid_now(m)
        inactive = root / ("inactive-" + directory.name.removeprefix(".staging-"))
        require(not os.path.lexists(inactive), "Inactive path already exists")
        directory.rename(inactive)
        return {"state": "staged", "directory": str(inactive), "feed_sha256": hashlib.sha256(raw).hexdigest(),
                **{k: m[k] for k in ("build_id", "version", "sequence", "archive_sha256")}}
    except BaseException:
        if directory.exists():
            shutil.rmtree(directory)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Existing private staging directory (0700)")
    parser.add_argument("--public-key", required=True, help="Independently pinned Ed25519 public key (hex)")
    parser.add_argument("--current-version")
    parser.add_argument("--current-sequence", type=int)
    parser.add_argument("--current-build-id")
    args = parser.parse_args(argv)
    try:
        require(HEX.fullmatch(args.public_key), "Invalid release public key")
        result = stage(args.root, bytes.fromhex(args.public_key), current_version=args.current_version,
                       current_sequence=args.current_sequence, current_build_id=args.current_build_id)
    except Mismatch as err:
        parser.exit(2, f"{err}\n")
    except ImportError:
        parser.exit(2, "Ed25519 support requires cryptography\n")
    except (OSError, ValueError, RecursionError, http.client.HTTPException, tarfile.TarError):
        parser.exit(2, "Could not stage the signed stable release\n")
    print(json.dumps(result or {"state": "current"}))


if __name__ == "__main__":
    main()
