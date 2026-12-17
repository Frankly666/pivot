"""Explicitly pinned immutable GitHub Release source for first installation.

The caller supplies ``--tag vX.Y.Z`` and the full 40-hex ``--commit`` after
reading them independently from GitHub, plus a ``stable`` (default) or ``test``
source channel. No trust anchor lives in this checkout: the tag commit precedes
its Release's source archive, so a committed pin or archive SHA-256 could only
be self-referential. Identity is proven at install time against GitHub's
immutable Release metadata (repository id, immutable/draft/prerelease state,
annotated tag and exact commit), and every archive file is compared byte for
byte with the Git blob of that exact commit.

Release/asset digests that arrive *with* the download are metadata to check,
never an independent trust source. The authoritative tree is the Git tree
fetched from the original repository's annotated tag; if an asset is missing,
ambiguous or its reported digest disagrees with its bytes, that is a hard
failure, not a reason to fall back to a branch or another mirror.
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

# No pin/key/channel file is read here: the caller supplies the exact tag and
# full commit SHA and the source channel explicitly. The web updater's channel
# binding lives in source_release_monitor, which this module never imports.
_API = f"/repos/{REPO}"
_MAX_ARCHIVE = 512 * 1024 * 1024
_MAX_FILES = 4000
_MAX_FILE = 64 * 1024 * 1024
_CHUNK = 65536
_SHA = re.compile(r"[0-9a-f]{40}")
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


def live_pin(tag, commit, channel=None):
    """Validate the caller's independently read identity and bind one channel.

    There is deliberately no committed pin, public key or channel file to read:
    those could never be published before the Release whose archive they claim
    to pin. Both values must be explicitly supplied and exactly shaped, and the
    caller must have checked them against GitHub out of band.
    """
    from . import source_release_monitor as discovery

    require(type(tag) is str and _TAG.fullmatch(tag) and type(commit) is str and _SHA.fullmatch(commit),
            "Supply an exact --tag vX.Y.Z and full 40-hex --commit")
    channel = discovery.source_channel() if channel is None else channel
    require(type(channel) is str and channel == discovery.source_channel()
            and channel in (discovery.STABLE, discovery.TEST), "Invalid source channel")
    return tag, commit, channel


@contextmanager
def response(host, path):
    """Direct HTTPS only; no environment credentials, proxies or auto-redirects.

    An optional deployment-owned read credential is attached by api_headers()
    only for requests whose host is exactly api.github.com. Never follow the
    archive redirect with an Authorization header.
    """
    from . import github_read_credential as credential

    headers = {"User-Agent": "Pivot-stable", "Accept-Encoding": "identity",
               "X-GitHub-Api-Version": "2022-11-28"}
    with closing(http.client.HTTPSConnection(host, timeout=25)) as conn:
        conn.request("GET", path, headers=credential.api_headers(headers, host))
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
    from . import github_read_credential as credential

    credential.reload()
    deadline = time.monotonic() + 30
    with response("api.github.com", _API + path) as stream:
        raw = bytearray()
        for piece in chunks(stream, 512 * 1024):
            if time.monotonic() >= deadline:
                raise Mismatch("Release metadata timed out")
            raw.extend(piece)
    return canonical(raw)


def release_identity(tag, commit, channel=None):
    """Verify the original repo's immutable Release and exact annotated tag.

    ``stable`` accepts only a published, immutable, non-prerelease Release;
    ``test`` only a published, immutable prerelease of the same repository.
    Neither channel can see the other's Release as a source.
    """
    from . import source_release_monitor as discovery

    tag, commit, channel = live_pin(tag, commit, channel)
    repo = _read("")
    require(type(repo.get("id")) is int and repo["id"] == REPO_ID and repo.get("full_name") == REPO
            and repo.get("private") is False and repo.get("archived") is False
            and repo.get("visibility") == "public", "Source repository identity differs")
    release = _read("/releases/tags/" + tag)
    require(release.get("tag_name") == tag and release.get("draft") is False
            and release.get("prerelease") is (channel == discovery.TEST)
            and release.get("immutable") is True
            and release.get("html_url") == f"https://github.com/{REPO}/releases/tag/{tag}",
            "Not the pinned published immutable Release for this channel")
    published = release.get("published_at")
    require(type(published) is str
            and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", published),
            "Missing publication time")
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


def archive_identity(release, tag, commit, channel=None):
    """Select the exact source archive attached to the verified Release.

    The asset's digest, name, size and URL are checked as GitHub-reported
    metadata and rechecked against the downloaded bytes, but they are never an
    independent trust anchor: every extracted blob must also equal the Git blob
    of the caller's exact commit before any build or database work starts.
    """
    from . import source_release_monitor as discovery

    tag, commit, channel = live_pin(tag, commit, channel)
    require(type(release) is dict and release.get("tag_name") == tag
            and release.get("draft") is False and release.get("prerelease") is (channel == discovery.TEST)
            and release.get("immutable") is True, "Release differs from the verified identity")
    assets = release.get("assets")
    require(type(assets) is list and 0 < len(assets) <= 1000, "Invalid asset listing")
    name = f"pivot-{tag[1:]}.tar.gz"
    matched = [a for a in assets if type(a) is dict and a.get("name") == name]
    require(len(matched) == 1, "Exact source archive is missing or ambiguous")
    asset = matched[0]
    size, digest = asset.get("size"), asset.get("digest")
    require(asset.get("state") == "uploaded" and type(size) is int
            and 0 < size <= _MAX_ARCHIVE and type(digest) is str
            and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
            and asset.get("browser_download_url") ==
            f"https://github.com/{REPO}/releases/download/{tag}/{name}",
            "Source archive metadata is not the immutable Release's uploaded asset")
    return name, size, digest.removeprefix("sha256:")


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
    require(_REQUIRED <= hashes.keys(), "Incomplete source tree")
    return hashes


def git_blobs(checkout, commit):
    """SHA-1 blob identities of the exact commit's tree (independent of the archive)."""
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
            "Web build table does not match the local asset pin")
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


def checkout(root, tag, commit, channel=None):
    """Fetch the same annotated tag and prove the exact commit is checked out.

    This gives the independent Git-object authority: ``git_blobs`` of the
    fetched commit must equal the archive's blob identities before any build or
    database work starts. The tag's Release must still match the bound channel.
    """
    tag, commit, channel = live_pin(tag, commit, channel)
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
