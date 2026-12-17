"""Stage one already approved immutable Pivot release. Never activate or modify an existing slot."""

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from . import activation_receipt, source_service
from .stage_release import REPO, private_root, require, version

_ORIGIN = f"https://github.com/{REPO}.git"
_REGISTRY = "https://registry.npmjs.org/"
_PINNED = ("pyproject.toml", "alembic.ini", "migrations", "frontend/package.json",
           "frontend/package-lock.json", "frontend/vite.config.ts")
_GIT_ENV = dict(PATH="/usr/bin:/bin", LC_ALL="C", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="https")


def _transport(*, npm):
    # Support provisioned network egress without inheriting process credentials into builds.
    env = {}
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    if proxy:
        parsed = urlsplit(proxy)
        require(parsed.scheme in ("http", "https") and parsed.hostname and parsed.username is None
                and parsed.password is None and parsed.path in ("", "/") and not parsed.query and not parsed.fragment,
                "Expected a credential-free deployment proxy")
        env["HTTPS_PROXY"] = proxy
    ca = os.environ.get("NODE_EXTRA_CA_CERTS" if npm else "SSL_CERT_FILE")
    if ca:
        path = Path(ca)
        require(path.is_absolute() and path.is_file() and not path.stat().st_mode & 0o022,
                "Expected a provisioned CA bundle")
        env["NODE_EXTRA_CA_CERTS" if npm else "GIT_SSL_CAINFO"] = ca
    return env


def _git(root, *args):
    return subprocess.check_output(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "http.followRedirects=false",
         "-c", "core.fsmonitor=false", "-C", str(root), *args],
        stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90,
        env=_GIT_ENV | _transport(npm=False) if args[0] == "fetch" else _GIT_ENV,
    )


def _fetch(root, tag):
    ref = "refs/tags/" + tag
    _git(root, "init", "--quiet", "--template=")
    _git(root, "remote", "add", "origin", _ORIGIN)
    _git(root, "fetch", "--quiet", "--depth=1", "--no-tags", "origin", f"{ref}:{ref}")


def _check_tree(root, current_root, tag, commit):
    ref = "refs/tags/" + tag
    header = _git(root, "cat-file", "tag", ref).splitlines()[:3]
    require(header == [f"object {commit}".encode(), b"type commit", f"tag {tag}".encode()],
            "Annotated tag does not match the confirmed source")
    entries = _git(root, "ls-tree", "-rz", commit).split(b"\0")[:-1]
    require(entries and all(e.startswith((b"100644 blob ", b"100755 blob ")) for e in entries),
            "Unsupported links or submodules")
    current = _git(current_root, "ls-tree", "-z", "HEAD", "--", *_PINNED)
    require(len(current.split(b"\0")) == len(_PINNED) + 1
            and current == _git(root, "ls-tree", "-z", commit, "--", *_PINNED),
            "Dependency, build configuration or database change requires a managed upgrade")


def _tool_path():
    # A provisioned Node install can live under /opt. Do not carry arbitrary PATH entries over.
    node = Path(shutil.which("node") or "/usr/bin/node")
    require(node.is_absolute(), "Use an absolute Node toolchain path")
    bindir = node.parent.resolve(strict=True)
    require(all(not path.stat().st_mode & 0o022 for path in (bindir, *bindir.parents)),
            "Unsafe Node toolchain directory")
    return str(bindir) + ":/usr/local/bin:/usr/bin:/bin"


def _build(root):
    # Keep npm and node_modules out of the checkout that will be served.
    with tempfile.TemporaryDirectory(dir=root.parent, prefix=".web-") as tmp:
        web = shutil.copytree(root / "frontend", Path(tmp) / "frontend")
        require(not any((web / name).exists() for name in (".npmrc", "npm-shrinkwrap.json", "dist", "node_modules")),
                "Unexpected Web build inputs")
        lock = json.loads((web / "package-lock.json").read_bytes())
        require(lock["lockfileVersion"] == 3 and all(
            not pkg.get("link") and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+[-a-zA-Z0-9.]*", pkg["version"])
            and ("resolved" not in pkg or pkg["resolved"].startswith(_REGISTRY))
            for name, pkg in lock["packages"].items() if name
        ), "Expected the pinned npm registry and exact versions")
        # Only the provisioned service toolchain is used. No shell, lifecycle hooks or caller secrets.
        env = dict(PATH=_tool_path(), HOME=tmp, LC_ALL="C", NPM_CONFIG_USERCONFIG=os.devnull,
                   NPM_CONFIG_GLOBALCONFIG=str(Path(tmp) / "npmrc"), NPM_CONFIG_REGISTRY=_REGISTRY)
        for command in (
            ["npm", "ci", "--legacy-peer-deps", "--ignore-scripts", "--no-audit", "--no-fund", "--fetch-retries=1"],
            ["node", "node_modules/vite/bin/vite.js", "build"],
        ):
            process_env = env | _transport(npm=True) if command[0] == "npm" else env
            subprocess.run(command, check=True, timeout=300, cwd=web, env=process_env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        (web / "dist").rename(root / "frontend/dist")


def _asset_pin(root):
    hashes = {}
    dist = root / "frontend/dist"
    require(dist.resolve(strict=True) == dist and dist.is_dir(), "Invalid build output")
    remaining = 64 * 1024 * 1024
    for path in dist.rglob("*"):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= remaining,
                "Invalid asset or oversized Web build")
        remaining -= info.st_size
        with path.open("rb") as stream:
            hashes[path.relative_to(root).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    pin = source_service.digest(activation_receipt.encode(hashes))
    source_service.assets(root, pin)
    return pin


def stage_release(*, current_root: Path, slots: Path, tag: str, commit: str) -> tuple[Path, str]:
    """Called after fresh release verification under the deployment's exclusive update lock."""
    require(os.geteuid() != 0 and isinstance(tag, str) and tag.startswith("v")
            and isinstance(commit, str) and re.fullmatch("[a-f0-9]{40}", commit), "Invalid staging request")
    version(tag[1:])
    slots = private_root(slots)
    current = current_root.resolve(strict=True)
    require(not slots.is_relative_to(current), "Slots must be separate from the active source")
    with tempfile.TemporaryDirectory(dir=slots, prefix=".incoming-") as tmp:
        root = Path(tmp) / "checkout"
        root.mkdir(mode=0o700)
        _fetch(root, tag)
        _check_tree(root, current, tag, commit)
        _git(root, "checkout", "--quiet", "--detach", commit)
        source_service.checkout(root, tag, commit)
        _build(root)
        pin = _asset_pin(root)
        source_service.checkout(root, tag, commit)
        ready = slots / f"slot-{commit[:12]}-{Path(tmp).name.removeprefix('.incoming-')}"
        require(not os.path.lexists(ready), "Existing slot")
        root.rename(ready)
    return ready, pin
