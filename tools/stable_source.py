"""Pinned immutable GitHub Release source for first installation and web updates.

The original immutable Release is the only authority. ``PIN`` is an independent
trust anchor: an exact ``vX.Y.Z`` tag and the full annotated-tag commit SHA. It
is deliberately empty until a real immutable non-prerelease Release exists in
the original repository; no branch, WIP commit, tag without a Release, demo or
third-party mirror can stand in for it.

There is no signed channel and no download-supplied key here. Identity is bound
by GitHub's immutable Release metadata (repository id, tag, annotated-tag SHA,
commit), by the independently pinned tag/commit, and by the source archive's
SHA-256 recorded in ``tools/first_install_pin.json`` in this trusted checkout.
That digest is recomputed from the exact downloaded bytes, never read from the
download. ``tools/source_release_monitor.py`` is the web updater's source of
the same tag and commit.
"""

import hashlib
import http.client
import json
import os
import re
import stat
import subprocess
import tarfile
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from .check_release_publication import REPO, REPO_ID, Mismatch, invalid_constant, unique_object

# Independent pin: (tag, 40-hex commit) of the first official immutable Release.
# Empty by design until a real immutable Release is published and independently
# confirmed. Do not fill this from a branch, draft, prerelease or a plain tag.
PIN = ("", "")
PIN_FILE = "first_install_pin.json"
_API = f"/repos/{REPO}"
_MAX_ARCHIVE = 512 * 1024 * 1024
_MAX_FILES = 4000
_MAX_FILE = 64 * 1024 * 1024
_CHUNK = 65536
_SHA = re.compile(r"[0-9a-f]{40}")
_HEX = re.compile(r"[0-9a-f]{64}")
_TAG = re.compile(r"v(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}")
ORIGIN = f"https://github.com/{REPO}.git"
CDN = "release-assets.githubusercontent.com"
CHUNK = 65536
# GitHub codeload archives contain the whole tracked tree of the pinned commit.
# The exact blob comparison against the fetched Git objects is the real authority;
# this only rejects paths that must never be extracted (VCS data, caches, dot dirs).
_REJECT_PARTS = frozenset({".git", ".pytest_cache", ".ruff_cache", ".artifacts",
                          "node_modules", ".venv", "__pycache__", ".claude"})
_REQUIRED = {"alembic.ini", "pyproject.toml", "frontend/package.json", "frontend/package-lock.json",
             "frontend/vite.config.ts", "frontend/index.html", "pivot_app/main.py",
             "tools/source_service.py", "tools/source_release_monitor.py",
             "migrations/versions/0001_initial_9_tables.py", "migrations/versions/0002_jobs_available_at.py"}
_GIT_ENV = dict(PATH="/usr/bin:/bin", LC_ALL="C", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="https")
_GIT_PROXY = {"proxy": None, "ca": None, "fetch_origin": None}


def require(ok, reason):
    if not ok:
        raise Mismatch(reason)


def canonical(raw):
    doc = json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_constant)
    require(type(doc) is dict, "Expected a JSON object")
    return doc


def positive(n, limit=2**53 - 1):
    return type(n) is int and 0 < n <= limit


def version(value):
    require(isinstance(value, str) and
            re.fullmatch(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", value),
            "Invalid stable version")
    return tuple(map(int, value.split(".")))


def private_root(root):
    """Require an existing, private, owner-only directory with safe ancestors."""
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


def pin_record():
    """Read the independently provisioned source digest from the trusted checkout."""
    path = Path(__file__).resolve().parent / PIN_FILE
    with open(path, "rb", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW)) as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "Untrusted pin path")
        doc = canonical(stream.read(1024 * 1024))
    tag, commit = PIN
    require(doc.keys() == {"v", "tag", "commit", "archive"}
            and type(doc["v"]) is int and doc["v"] == 1
            and doc["tag"] == tag and doc["commit"] == commit
            and type(doc["archive"]) is dict
            and doc["archive"].keys() == {"name", "size", "sha256"}
            and type(doc["archive"]["name"]) is str
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\.tar\.gz", doc["archive"]["name"])
            and type(doc["archive"]["size"]) is int and 0 < doc["archive"]["size"] <= _MAX_ARCHIVE
            and type(doc["archive"]["sha256"]) is str and _HEX.fullmatch(doc["archive"]["sha256"]),
            "Incomplete independent release pin")
    return doc


def live_pin():
    tag, commit = PIN
    require(_TAG.fullmatch(tag) and _SHA.fullmatch(commit),
            "No independently pinned official immutable Release")
    require(pin_record()["tag"] == tag and pin_record()["commit"] == commit,
            "Pin file does not match the independent release pin")
    return tag, commit


@contextmanager
def response(host, path):
    """Direct HTTPS only; no environment credentials, proxies or auto-redirects."""
    with closing(http.client.HTTPSConnection(host, timeout=25)) as conn:
        conn.request("GET", path, headers={"User-Agent": "Pivot-stable", "Accept-Encoding": "identity",
                                          "X-GitHub-Api-Version": "2022-11-28"})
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
        require(re.fullmatch(r"[0-9]{1,10}", sizes[0]), "Invalid response length")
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


def _read(path):
    # Host and routes are fixed here; never taken from a response or a download.
    deadline = time.monotonic() + 30
    with response("api.github.com", _API + path) as stream:
        raw = bytearray()
        for piece in chunks(stream, 512 * 1024):
            if time.monotonic() >= deadline:
                raise Mismatch("Release metadata timed out")
            raw.extend(piece)
    return canonical(raw)


def release_identity():
    """Verify that the pinned Release is immutable, public, stable and exact."""
    tag, commit = live_pin()
    repo = _read("")
    require(type(repo.get("id")) is int and repo["id"] == REPO_ID and repo.get("full_name") == REPO
            and repo.get("private") is False and repo.get("archived") is False
            and repo.get("visibility") == "public", "Source repository identity differs")
    release = _read("/releases/tags/" + tag)
    require(release.get("tag_name") == tag and release.get("draft") is False
            and release.get("prerelease") is False and release.get("immutable") is True
            and release.get("html_url") == f"https://github.com/{REPO}/releases/tag/{tag}",
            "Not the pinned published immutable stable Release")
    ref = _read(f"/git/ref/tags/{tag}")
    require(ref.get("ref") == "refs/tags/" + tag and type(ref.get("object")) is dict
            and ref["object"].get("type") == "tag" and type(ref["object"].get("sha")) is str
            and _SHA.fullmatch(ref["object"]["sha"]), "Unexpected tag ref")
    tag_sha = ref["object"]["sha"]
    annotated = _read("/git/tags/" + tag_sha)
    require(annotated.get("sha") == tag_sha and annotated.get("tag") == tag
            and type(annotated.get("object")) is dict and annotated["object"].get("type") == "commit"
            and annotated["object"].get("sha") == commit, "Annotated tag differs from the pinned commit")
    return tag, commit, release


def archive_identity(release):
    """Bind the exact source archive to the independently pinned digest."""
    tag, _ = live_pin()
    pin = pin_record()["archive"]
    name, size, digest = pin["name"], pin["size"], pin["sha256"]
    assets = release.get("assets")
    require(type(assets) is list and 0 < len(assets) <= 1000, "Invalid asset listing")
    matched = [a for a in assets if type(a) is dict and a.get("name") == name]
    require(len(matched) == 1, "Pinned source archive is missing or ambiguous")
    asset = matched[0]
    require(asset.get("state") == "uploaded" and asset.get("size") == size
            and asset.get("digest") == "sha256:" + digest
            and asset.get("browser_download_url") ==
            f"https://github.com/{REPO}/releases/download/{tag}/{name}",
            "Archive metadata differs from the independent pin")
    return name, size, digest


def _download_url(tag, name):
    return f"/{REPO}/releases/download/{tag}/{name}"


@contextmanager
def download_archive(tag, name, size, digest, directory):
    """Yield the exact pinned archive from github.com or its approved asset CDN."""
    with tempfile.TemporaryFile(dir=directory) as output:
        def receive(stream):
            seen = hashlib.sha256()
            n = 0
            for piece in chunks(stream, size, exact=True):
                output.write(piece)
                seen.update(piece)
                n += len(piece)
            require(n == size and seen.hexdigest() == digest, "Archive digest failed")
            output.seek(0)
            return output

        with response("github.com", _download_url(tag, name)) as stream:
            if stream.status == 200:
                yield receive(stream)
                return
            require(stream.status == 302, "Release archive unavailable")
            path = cdn_path(stream.headers)
        with response(CDN, path) as stream:
            yield receive(stream)


def _valid_name(name):
    parts = name.split("/")
    return (0 < len(name) <= 320
            and not any(p in _REJECT_PARTS for p in parts)
            and all(re.fullmatch(r"\.?[A-Za-z0-9_][A-Za-z0-9_.-]{0,159}", p) for p in parts))


def extract_source(archive, directory):
    """Extract the pinned source tree with exact names, no links and no executables."""
    archive.seek(0)
    hashes, total, count = {}, 0, 0
    with tarfile.open(fileobj=archive, mode="r:gz") as tar:
        for member in tar:
            name = member.name
            prefix, sep, relative = name.partition("/")
            require(sep and re.fullmatch(r"[A-Za-z0-9_.-]{1,160}", prefix), "Unexpected archive root")
            require(member.isfile() and not member.linkname and _valid_name(relative)
                    and 0 <= member.size <= _MAX_FILE and relative not in hashes,
                    "Unexpected source archive entry")
            path = directory / relative
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            source = tar.extractfile(member)
            require(source is not None, "Missing source file")
            digest = hashlib.sha256()
            left = member.size
            with path.open("xb") as target:
                while left:
                    piece = source.read(min(left, _CHUNK))
                    require(piece, "Truncated source file")
                    target.write(piece)
                    digest.update(piece)
                    left -= len(piece)
            hashes[relative] = digest.hexdigest()
            total += member.size
            count += 1
            require(count <= _MAX_FILES and total <= _MAX_ARCHIVE, "Source archive too large")
    require(_REQUIRED <= hashes.keys(), "Incomplete pinned source tree")
    return hashes


def git_blobs(checkout, commit):
    """SHA-1 blob identities of the exact pinned commit (independent of the archive)."""
    objects = {}
    try:
        text = subprocess.check_output(
            ["git", "-C", str(checkout), "ls-tree", "-r", "-z", commit],
            env=_GIT_ENV | {"GIT_OPTIONAL_LOCKS": "0"}, timeout=30, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as error:
        raise Mismatch("Could not read pinned Git tree") from error
    for line in text.split(b"\0")[:-1]:
        meta, sep, name = line.partition(b"\t")
        require(sep and len(meta.split()) == 3, "Unexpected Git tree entry")
        mode, kind, sha = meta.split()
        require(kind == b"blob" and mode in (b"100644", b"100755")
                and re.fullmatch(rb"[0-9a-f]{40}", sha), "Unsupported Git tree object")
        objects[name.decode("ascii")] = sha.decode("ascii")
    require(_REQUIRED <= objects.keys(), "Incomplete pinned Git tree")
    return objects


def archive_blobs(archive):
    """SHA-1 blob identities of exactly the extracted archive entries."""
    archive.seek(0)
    hashes = {}
    with tarfile.open(fileobj=archive, mode="r:gz") as tar:
        for member in tar:
            prefix, sep, relative = member.name.partition("/")
            require(sep and re.fullmatch(r"[A-Za-z0-9_.-]{1,160}", prefix)
                    and member.isfile() and _valid_name(relative) and relative not in hashes,
                    "Unexpected source archive entry")
            source = tar.extractfile(member)
            require(source is not None, "Missing source file")
            # Git blob SHA-1 covers the "blob <size>\0" header plus contents.
            blob = hashlib.sha1(f"blob {member.size}\0".encode())
            while piece := source.read(_CHUNK):
                blob.update(piece)
            hashes[relative] = blob.hexdigest()
    require(_REQUIRED <= hashes.keys(), "Incomplete archive source tree")
    return hashes


def web_assets(root, assets_sha256):
    """Read the exact locally built Web assets; never serve the source tree."""
    from . import activation_receipt

    content, hashes = {}, {}
    dist = root / "frontend" / "dist"
    require(dist.resolve(strict=True) == dist and dist.is_dir(), "Invalid Web directory")
    remaining = 64 * 1024 * 1024
    for path in sorted(dist.rglob("*")):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        relative = path.relative_to(dist).as_posix()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= remaining
                and info.st_uid == os.getuid() and not info.st_mode & 0o022
                and (relative == "index.html" or re.fullmatch(
                    r"assets/[A-Za-z0-9_][A-Za-z0-9_.-]{0,155}\.(js|css|woff2|svg|png)", relative)),
                "Unexpected Web build entry")
        raw = path.read_bytes()
        remaining -= len(raw)
        require(remaining >= 0, "Web build too large")
        content[relative] = raw
        hashes["frontend/dist/" + relative] = hashlib.sha256(raw).hexdigest()
    require("index.html" in content
            and hashlib.sha256(activation_receipt.encode(hashes)).hexdigest() == assets_sha256,
            "Web build table does not match its independent pin")
    entry = source_service_assets_entry(content, hashes)
    return content, entry


def source_service_assets_entry(content, hashes):
    from html.parser import HTMLParser

    class Scripts(HTMLParser):
        entries = []

        def handle_starttag(self, tag, attrs):
            if tag == "base" or (tag == "script" and len(dict(attrs)) != len(attrs)):
                raise Mismatch("Ambiguous selected entry")
            if tag == "script":
                attrs = dict(attrs)
                src = attrs.get("src")
                if (attrs.get("type") != "module" or not isinstance(src, str)
                        or not re.fullmatch(r"/pivot2/assets/[A-Za-z0-9_][A-Za-z0-9_.-]{0,155}\.js", src)):
                    raise Mismatch("Unexpected script in selected page")
                self.entries.append(src)

        def handle_data(self, data):
            if self.cdata_elem == "script" and data.strip():
                raise Mismatch("Unexpected inline script")

    parser = Scripts()
    parser.feed(content["index.html"].decode("utf-8"))
    parser.close()
    require(len(parser.entries) == 1, "Expected the selected page's single module entry")
    entry = parser.entries[0]
    require("frontend/dist" + entry.removeprefix("/pivot2") in hashes,
            "Module entry is not in the Web build table")
    return entry


def _transport_env():
    # Provisioned egress only; never inherit credentials into a child process.
    env = {}
    proxy = _GIT_PROXY["proxy"]
    if proxy:
        parsed = urlsplit(proxy)
        require(parsed.scheme in ("http", "https") and parsed.hostname and parsed.username is None
                and parsed.password is None and parsed.path in ("", "/") and not parsed.query
                and not parsed.fragment, "Expected a credential-free deployment proxy")
        env["HTTPS_PROXY"] = proxy
    ca = _GIT_PROXY["ca"]
    if ca:
        require(ca.is_absolute() and ca.is_file() and not ca.stat().st_mode & 0o022,
                "Expected a provisioned CA bundle")
        env["GIT_SSL_CAINFO"] = str(ca)
    return env


def _git(root, *args):
    import subprocess

    return subprocess.check_output(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "http.followRedirects=false",
         "-c", "core.fsmonitor=false", "-C", str(root), *args],
        stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90,
        env=_GIT_ENV | (_transport_env() if args[0] == "fetch" else {}),
    )


def configure_transport(*, proxy=None, ca=None):
    """Explicit, credential-free egress settings for git fetch and npm.

    The API/archive HTTPS reads use the provisioned host's own trust store and
    direct https only; these values are for the two child build processes, which
    inherit no credentials from the installing shell. ``fetch_origin`` is only
    for a local fixture, never set by the CLI.
    """
    _GIT_PROXY.update(proxy=proxy, ca=Path(ca) if ca else None)
    _transport_env()  # validate before any child starts


def checkout(root, tag, commit):
    """Fetch the same pinned annotated tag and prove the exact commit is checked out.

    The archive bytes are already pinned by SHA-256. This gives an independent
    Git-object check: ``git_blobs`` of the fetched commit must equal the archive's
    blob identities before any build or database work starts.
    """
    live_pin()
    require(_TAG.fullmatch(tag) and _SHA.fullmatch(commit) and (tag, commit) == PIN,
            "Refusing an unpinned source revision")
    # The pinned archive has already been extracted into a fresh 0700 payload
    # directory when called from staging/first install. git init is safe on top
    # of it, and the checkout below must overwrite those files with the exact
    # tracked blobs; git status then proves there are no extra files.
    if os.path.lexists(root):
        require(root.is_dir() and not any(p.is_symlink() for p in root.rglob("*")),
                "Expected a regular source directory")
    else:
        root.mkdir(mode=0o700)
    _git(root, "init", "--quiet", "--template=")
    _git(root, "remote", "add", "origin", ORIGIN)
    fetch_origin = _GIT_PROXY["fetch_origin"] or ORIGIN
    if fetch_origin != ORIGIN:
        # Only an explicitly substituted test origin may differ; production
        # always fetches the original repository URL that checkout() verifies.
        _git(root, "remote", "set-url", "origin", fetch_origin)
    _git(root, "fetch", "--quiet", "--depth=1", "--no-tags", "origin",
         f"refs/tags/{tag}:refs/tags/{tag}")
    if fetch_origin != ORIGIN:
        _git(root, "remote", "set-url", "origin", ORIGIN)
    ref = "refs/tags/" + tag
    header = _git(root, "cat-file", "tag", ref).splitlines()[:3]
    require(header == [f"object {commit}".encode(), b"type commit", f"tag {tag}".encode()],
            "Annotated tag does not match the pinned commit")
    # The extracted payload is untracked from Git's perspective; --force makes
    # Git replace those bytes with the exact tracked blobs of the pinned commit.
    _git(root, "checkout", "--quiet", "--force", "--detach", commit)
    require(_git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip() == commit,
            "Checked out a different commit")
    entries = _git(root, "ls-tree", "-rz", commit).split(b"\0")[:-1]
    require(entries and all(e.startswith((b"100644 blob ", b"100755 blob ")) for e in entries),
            "Unsupported links or submodules")
    require(not _git(root, "status", "--porcelain=v1", "--untracked-files=all"),
            "Source checkout is not clean")
    return root
