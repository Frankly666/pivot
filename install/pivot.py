"""Pivot V1 Linux first install. Run ONLY after independent bootstrap SHA verification, with python3 -I -B."""
import argparse
import base64
from collections import namedtuple
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import errno
from functools import lru_cache
import gzip
import grp
import hashlib
import http.client
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import platform
import posixpath
import pwd
import re
import secrets
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import tarfile
import tempfile
from threading import Lock
import time
import zlib
from urllib.parse import quote, urlsplit

MIB = 1024 * 1024
SHA = r"[0-9a-f]{64}"
VERSION = r"(?:0|[1-9]\d{0,8})(?:\.(?:0|[1-9]\d{0,8})){2}"
FEEDBACK_REPOSITORY = r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}/[A-Za-z0-9_.-]{1,100}"
MAGPIE = "https://usemagpie.ai/files/v0.1.5565/magpie-cli-linux-amd64"
MAGPIE_SHA = "a934c87fe4b876a6736f68bf1ef047a81391693b81e6965f1c9fae09c4bf504c"
MAGPIE_SIZE = 98754722
GH_VERSION = "2.100.0"
GH_URL = f"https://github.com/cli/cli/releases/download/v{GH_VERSION}/gh_{GH_VERSION}_linux_amd64.tar.gz"
GH_ARCHIVE_SIZE = 15152253
GH_ARCHIVE_SHA = "e4d4bb4498e8d007abe545b6568926793ace1b6447da598294a610018cb164be"
GH_MEMBER = f"gh_{GH_VERSION}_linux_amd64/bin/gh"
GH_SHA = "553949e2efa12842771efe6012aa4de21f1d591530ec17fc435f610f10e017ee"
SERVICE_ACCOUNT = "pivot2"
INGRESS_ACCOUNT = "pivot2-ingress"
UPDATER_ACCOUNT = "pivot2-updater"
INSTALLER_DIR = Path("/usr/local/libexec/pivot2-v1")
INSTALLER_GUARD = INSTALLER_DIR / "bootstrap.py"
MANAGED_GH = INSTALLER_DIR / "gh"
GITHUB_READ_TOKEN = Path("/etc/pivot2-github.token")
SIGSTORE_ROOT = INSTALLER_DIR / "trusted-root.jsonl"
SYSTEM_UNIT = Path("/etc/systemd/system/pivot2-v1.service")
UPDATER_UNIT_NAME = "pivot2-v1-updater.service"
UPDATER_UNIT = Path("/etc/systemd/system") / UPDATER_UNIT_NAME
UPDATER_CODE = Path("/opt/pivot2-v1-updater/code")
UPDATER_RUNTIME = Path("/opt/pivot2-v1-updater/runtime")
UPDATER_ROOT = Path("/var/lib/pivot2-v1-updater")
UPDATER_PRIVATE = Path("/var/lib/pivot2-v1-updater-private")
UPDATER_PYTHON = UPDATER_RUNTIME / "bin/python"
UPDATER_DB_ROLE = "pivot2_updater"
UPDATER_DB_DESCRIPTION = UPDATER_PRIVATE / "database.json"
UPDATE_CONFIG = Path("/etc/pivot2-v1")
UPDATE_PROFILE = UPDATE_CONFIG / "release-profile.json"
UPDATE_RECEIPT = UPDATE_CONFIG / "receipt"
UPDATER_RULE = Path("/etc/polkit-1/rules.d/50-pivot2-v1-updater.rules")
UNIT_LOCATIONS = (
    Path("/etc/systemd/system/pivot2-v1.service"),
    Path("/run/systemd/system/pivot2-v1.service"),
    Path("/usr/lib/systemd/system/pivot2-v1.service"),
    Path("/lib/systemd/system/pivot2-v1.service"),
)
UPDATER_UNIT_LOCATIONS = (
    UPDATER_UNIT,
    Path("/run/systemd/system") / UPDATER_UNIT_NAME,
    Path("/usr/lib/systemd/system") / UPDATER_UNIT_NAME,
    Path("/lib/systemd/system") / UPDATER_UNIT_NAME,
)
RUNTIME_GLIBC = (2, 28)
BUNDLED_PG_BIN = Path("runtime/lib/python3.12/site-packages/pgserver/pginstall/bin")
PG_HOME = Path("/opt/pivot-pgserver-0.1.4")
# These hashes already belong to the reviewed CI lock. They are not added to the
# published runtime wheelhouse: that wheelhouse is part of the immutable foundation
# a web update is forbidden to change.
PG_WHEELS = (
    ("fasteners", "0.20", "9422c40d1e350e4259f509fb2e608d6bc43c0136f79a00db1b49046029d0b3b7",
     18702, "/packages/51/ac/e5d886f892666d2d1e5cb8c1a41146e1d79ae8896477b1153a21711d3b44/fasteners-0.20-py3-none-any.whl"),
    ("platformdirs", "4.15.1", "0240841bd188c9faa801d410c660650f3996f9e88c630ac94a3e7d9649f0b630",
     95574, "/packages/7f/ce/807b8c140698bef8dcd0d878ac05772db37971ba7c31f735aaba62632987/platformdirs-4.15.1-py3-none-any.whl"),
    ("psutil", "7.2.2", "076a2d2f923fd4821644f5ba89f059523da90dc9014e85f8e45a5774ca5bc6f9",
     155560, "/packages/b5/70/5d8df3b09e25bce090399cf48e452d25c935ab72dad19406c77f4e828045/psutil-7.2.2-cp36-abi3-manylinux2010_x86_64.manylinux_2_12_x86_64.manylinux_2_28_x86_64.whl"),
    ("pgserver", "0.1.4", "1a5d07c61d51f2abfef4ef61e2ef5cd014b994f7e09de8d3c140d2cf370e84a8",
     11266316, "/packages/cf/f1/c9d717f66d2e4a27801577e1ae233c25aa88db875c586ac3ebe7d73b6b75/pgserver-0.1.4-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"),
)
PYTHON_VERSION = "3.12.16"
PYTHON_RELEASE = "20261215"
PYTHON_URL = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/"
    f"{PYTHON_RELEASE}/cpython-{PYTHON_VERSION}%2B{PYTHON_RELEASE}-"
    "x86_64-unknown-linux-gnu-install_only.tar.gz"
)
PYTHON_ARCHIVE_SIZE = 59846364
PYTHON_ARCHIVE_SHA = "bcf13b51a5db1de95ae4e72498c0d46f14dd79a7fee55b58cb7f4166687b9093"
PYTHON_HOME = Path(f"/opt/pivot-python-{PYTHON_VERSION}")
PYTHON_BIN = PYTHON_HOME / "bin/python3.12"
FIELDS = frozenset("""
v purpose channel version build_id build_tree os arch sequence published_at expires_at
bootstrap_sha256 bootstrap_size archive_sha256 archive_size files file_sizes
magpie_url magpie_sha256 magpie_size
""".split())
SOURCE_FIELDS = (FIELDS - {"archive_sha256", "archive_size"}) | {"mode"}
REQUIRED = frozenset("""
deploy/preview.py deploy/preview_web.py deploy/cloud_service.py deploy/cloud_web.py
deploy/magpie-release.lock frontend/dist/index.html pivot_app/main.py alembic.ini pyproject.toml
""".split())
SOURCE_PACKAGES = ("pivot_ai", "pivot_app", "pivot_cloud", "pivot_im", "pivot_ledger",
                   "pivot_loop", "pivot_release_update", "pivot_tools", "pivot_worker")
SOURCE_REQUIRED = REQUIRED | frozenset(f"{name}/__init__.py" for name in SOURCE_PACKAGES) | frozenset("""
pivot_app/cloud_business.py pivot_cloud/auth.py pivot_cloud/gateway.py pivot_cloud/peer.py pivot_cloud/routes.py
pivot_worker/host.py migrations/env.py migrations/script.py.mako migrations/versions/0001_initial_9_tables.py
migrations/versions/0002_jobs_available_at.py migrations/versions/0003_scopes.py migrations/versions/0004_perf_indexes.py migrations/versions/0005_claim_index.py
agent/SYSTEM.md agent/rules/routing.md agent/rules/safety.md skills/pivot-super-agent/SKILL.md
plugins/input-only.json plugins/portable-readonly.json plugins/ide-review-sync/plugin.yaml plugins/ide-review-sync/run.sh
wheelhouse/requirements.txt packaging/install/README.md packaging/install/AGENT-INSTALL.md
packaging/install/knot-devcloud-domain.json
""".split()) | frozenset(path for plugin in ("research", "code-change", "external-publish")
                         for path in (f"plugins/{plugin}/plugin.yaml", f"plugins/{plugin}/skills/{plugin}/SKILL.md"))
SOURCE_PREFIXES = ("frontend/dist/", "deploy/", "migrations/", "plugins/", "skills/", "wheelhouse/",
                   *(name + "/" for name in SOURCE_PACKAGES))
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}


class Blocked(Exception):
    pass


class Planned(Exception):
    """A missing prerequisite the privileged install stage will provide."""


def require(condition, message):
    if not condition:
        raise Blocked(message)


def matches(pattern, value):
    return type(value) is str and bool(re.fullmatch(pattern, value, re.ASCII))


def feedback_repository(value):
    if value in (None, ""):
        return ""
    require(type(value) is str and matches(FEEDBACK_REPOSITORY, value)
            and value.split("/", 1)[1] not in {".", ".."},
            "--feedback-repository 须为 GitHub owner/repo，不能带协议、额外路径或空白。")
    return value


def number(value, limit, minimum=1):
    return type(value) is int and minimum <= value <= limit


def sha(data):
    return hashlib.sha256(data).hexdigest()


def stream_sha256(stream):
    """Hash without loading an archive or executable into memory; compatible with Python 3.6+."""
    digest = hashlib.sha256()
    while True:
        chunk = stream.read(MIB)
        if not chunk:
            return digest.hexdigest()
        digest.update(chunk)


def path_sha256(path):
    with Path(path).open("rb") as stream:
        return stream_sha256(stream)


def authority(url, scheme="https"):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    port = parsed.port
    suffix = f":{port}" if port else ""
    require(url == f"{scheme}://{host}{suffix}" and len(host) <= 253 and "." in host
            and port != {"https": 443, "http": 80}[scheme] and not host.endswith((".local", ".localhost", ".internal"))
            and matches(r"[a-z][a-z0-9-]{1,62}", host.rsplit(".", 1)[1])
            and all(matches(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", p) for p in host.split(".")),
            f"需要已获准的 {scheme.upper()} 域名，不要附路径、凭据、IP、默认端口或尾斜线。")
    return host + suffix


def physical(path):
    require(path.is_absolute() and path.resolve() == path, "请使用绝对路径，不能经过链接或上级跳转。")
    return path


def local_file(path):
    physical(path)
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "只接受独立普通文件。")
    return path.open("rb")


@contextmanager
def install_workdir():
    """Use a protected temporary parent when possible; sticky /tmp remains supported."""
    # /run is commonly noexec and too small for the unpacked application and wheels.
    candidates = [Path("/var/lib")] if os.geteuid() == 0 else []
    try:
        candidates.append(Path(pwd.getpwuid(os.getuid()).pw_dir))
    except (KeyError, RuntimeError):
        pass
    base = None
    for candidate in candidates:
        try:
            info = candidate.lstat()
        except OSError:
            continue
        if (stat.S_ISDIR(info.st_mode) and not stat.S_ISLNK(info.st_mode)
                and candidate.resolve() == candidate
                and info.st_uid in (0, os.geteuid()) and info.st_mode & 0o022 == 0
                and os.access(candidate, os.W_OK | os.X_OK)):
            base = candidate
            break
    with tempfile.TemporaryDirectory(prefix=".pivot-v1-", dir=str(base) if base else None) as folder:
        yield Path(folder).resolve()


@contextmanager
def fetch(source, path):
    if isinstance(source, Path):
        with local_file(source / path.lstrip("/")) as stream:
            yield stream
        return
    connection = http.client.HTTPSConnection(authority(source), timeout=20, context=ssl.create_default_context())
    try:
        connection.request("GET", path, headers={"Accept-Encoding": "identity"})
        with connection.getresponse() as response:
            require(response.status == 200 and response.getheader("Content-Encoding", "identity") == "identity",
                    f"下载失败（HTTP {response.status}），拒绝重定向或异常编码。")
            yield response
    finally:
        connection.close()


@contextmanager
def fetch_locked_magpie():
    """Follow only the fixed usemagpie.ai -> official GitHub release redirect, then verify pinned bytes."""
    parsed = urlsplit(MAGPIE)
    context = ssl.create_default_context()
    connection = http.client.HTTPSConnection(parsed.netloc, timeout=20, context=context)
    try:
        connection.request("GET", parsed.path, headers={"Accept-Encoding": "identity", "User-Agent": "Pivot-Linux-Installer"})
        with connection.getresponse() as reply:
            if reply.status == 200:
                require(reply.getheader("Content-Encoding", "identity") == "identity",
                        "Magpie 官方下载响应编码异常。")
                yield reply
                return
            require(reply.status == 302, f"Magpie 官方下载失败（HTTP {reply.status}）。")
            links = reply.headers.get_all("Location", [])
            expected = (f"https://github.com/yetone/magpie-releases/releases/download/"
                        f"v0.1.5565/magpie-cli-linux-amd64")
            require(links == [expected], "Magpie 官方下载跳到了未批准地址。")
    finally:
        connection.close()
    with _github_download(expected) as reply:
        yield reply


def write_verified(stream, target, length, expected, *, member_only=False):
    h = hashlib.sha256()
    with target.open("xb") as out:
        while length:
            chunk = stream.read(min(length, MIB))
            require(chunk, "制品没有下载完整。")
            length -= len(chunk)
            out.write(chunk)
            h.update(chunk)
        require((member_only or not stream.read(1)) and h.hexdigest() == expected, "制品长度或 SHA-256 不符。")


@contextmanager
def _github_download(url):
    """Fetch one pinned github.com asset after at most one GitHub release CDN redirect."""
    parsed = urlsplit(url)
    require(parsed.scheme == "https" and parsed.netloc == "github.com" and parsed.path.startswith("/")
            and not parsed.username and not parsed.password and not parsed.fragment,
            "不支持的固定下载地址。")
    context = ssl.create_default_context()
    connection = http.client.HTTPSConnection("github.com", timeout=20, context=context)
    try:
        connection.request("GET", parsed.path, headers={"Accept-Encoding": "identity", "User-Agent": "Pivot-Linux-Installer"})
        with connection.getresponse() as reply:
            if reply.status != 302:
                require(reply.status == 200 and reply.getheader("Content-Encoding", "identity") == "identity",
                        f"固定依赖下载失败（HTTP {reply.status}）。")
                yield reply
                return
            links = reply.headers.get_all("Location", [])
            require(len(links) == 1, "固定依赖下载重定向异常。")
            location = urlsplit(links[0])
            require(location.scheme == "https"
                    and location.hostname in ("release-assets.githubusercontent.com", "objects.githubusercontent.com")
                    and not location.username and not location.password and not location.fragment
                    and location.path.startswith("/"), "固定依赖下载跳转到未批准主机。")
            path = location.path + ("?" + location.query if location.query else "")
    finally:
        connection.close()
    connection = http.client.HTTPSConnection(location.hostname, timeout=20, context=context)
    try:
        connection.request("GET", path, headers={"Accept-Encoding": "identity", "User-Agent": "Pivot-Linux-Installer"})
        with connection.getresponse() as reply:
            require(reply.status == 200 and reply.getheader("Content-Encoding", "identity") == "identity",
                    f"固定依赖下载失败（HTTP {reply.status}）。")
            yield reply
    finally:
        connection.close()


def verify_signature(raw, signature, pem, trusted_sha, tmp):
    require(0 < len(raw) <= MIB and len(signature) == 64 and len(pem) < 2048
            and matches(SHA, trusted_sha) and sha(pem) == trusted_sha,
            "清单、签名或独立钉住的发布公钥不匹配。")
    lines = pem.splitlines()
    require(len(lines) >= 3 and lines[0] == b"-----BEGIN PUBLIC KEY-----"
            and lines[-1] == b"-----END PUBLIC KEY-----", "需要 Ed25519 公钥。")
    der = base64.b64decode(b"".join(lines[1:-1]), validate=True)
    require(len(der) == 44 and der[:12] == bytes.fromhex("302a300506032b6570032100"), "仅接受 Ed25519。")
    for name, data in [("manifest.json", raw), ("manifest.sig", signature), ("key.der", der)]:
        (tmp / name).write_bytes(data)
    openssl = system_tool("openssl")
    require(openssl is not None, "缺少 OpenSSL，无法验证本机签名模式。")
    command = [str(openssl), "pkeyutl", "-verify", "-pubin", "-keyform", "DER",
               "-inkey", "key.der", "-rawin", "-in", "manifest.json", "-sigfile", "manifest.sig"]
    require(subprocess.run(command, cwd=tmp, env=ENV, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=10).returncode == 0,
            "首装清单验签失败。")


def inspect(raw, version, now, *, snapshot=None, bootstrap=None):
    data = json.loads(raw)
    source = snapshot is not None
    require(isinstance(data, dict) and set(data) == (SOURCE_FIELDS if source else FIELDS)
            and json.dumps(data, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode() == raw,
            "不是规范的首装清单。")
    purpose, channel = ("pivot-intranet-source-v1", "internal-candidate") if source else (
        "pivot-first-install", "private-rc")
    stable = source and (
        getattr(snapshot, "github_stable", False) is True
        or getattr(snapshot, "github_candidate", None) is not None
    )
    if stable:
        channel = "stable"
    require(data["purpose"] == purpose and data["channel"] == channel
            and number(data["v"], 1) and number(data["sequence"], 2**53 - 1)
            and data["os"] == "linux" and data["arch"] == "x86_64"
            and matches(VERSION, version) and data["version"] == version
            and all(matches(r"[0-9a-f]{40}", data[k]) for k in ("build_id", "build_tree")),
            "发行渠道、系统、版本或构建不匹配。")
    if source:
        require(data["mode"] == "intranet-http"
                and data["build_id"] == snapshot.build_commit and data["build_tree"] == snapshot.build_tree
                and data["bootstrap_sha256"] == snapshot.bootstrap_sha256,
                "快照模式、构建提交、Git tree 或独立引导器摘要与批准记录不符。")
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    start, end = [datetime.strptime(data[k], fmt).replace(tzinfo=timezone.utc)
                  for k in ("published_at", "expires_at")]
    require(start <= now < end and (data["expires_at"] == NATIVE_TIME if stable else end <= start + timedelta(days=30)), "清单已过期或本机时间不正确。")
    if bootstrap is None:
        bootstrap = Path(__file__).read_bytes()
    require(number(data["bootstrap_size"], MIB) and len(bootstrap) == data["bootstrap_size"]
            and sha(bootstrap) == data["bootstrap_sha256"], "引导器版本不匹配。")
    require(data["magpie_url"] == MAGPIE and data["magpie_sha256"] == MAGPIE_SHA
            and data["magpie_size"] == MAGPIE_SIZE and type(data["magpie_size"]) is int,
            "Magpie 不是已锁定的官方版本。")
    files, sizes = data["files"], data["file_sizes"]
    required = STABLE_REQUIRED if stable else SOURCE_REQUIRED if source else REQUIRED
    require(isinstance(files, dict) and isinstance(sizes, dict)
            and required <= files.keys() == sizes.keys() and len(files) <= 6000,
            "不完整的安装文件清单。")
    if not source:
        require(matches(SHA, data["archive_sha256"]) and number(data["archive_size"], 512 * MIB),
                "不支持的安装归档大小或摘要。")
    for name, digest in files.items():
        parts = name.split("/")
        require(all(s not in ("", ".", "..") and len(s.encode()) <= 255 for s in parts)
                and parts[0] not in {"bin", ".git", "private-data", "state", "runtime"}
                and "\\" not in name and name.isprintable() and len(name.encode()) <= 1024
                and matches(SHA, digest) and number(sizes[name], 512 * MIB, 0), "文件清单异常。")
        if source:
            require(matches(r"[A-Za-z0-9._/-]+", name) and not any(p.startswith(".") for p in parts)
                    and (name in SOURCE_REQUIRED or name.startswith(SOURCE_PREFIXES)),
                    "快照含未获准的运行路径。")
    require(sum(sizes.values()) <= 1024 * MIB, "安装制品超出展开上限。")
    return data


def unpack(archive, target, data):
    # Authenticate the exact compressed file first. Bound the plaintext incl. headers and gzip trailer.
    target.mkdir(mode=0o700)
    seen = set()
    with gzip.open(archive, "rb") as gz, tempfile.TemporaryFile(dir=archive.parent) as buf:
        remaining = sum(data["file_sizes"].values()) + 16 * MIB
        while True:
            chunk = gz.read(MIB)
            if not chunk:
                break
            remaining -= len(chunk)
            require(remaining >= 0, "归档展开超出清单上限。")
            buf.write(chunk)
        buf.seek(0)
        with tarfile.open(fileobj=buf, mode="r:") as package:
            for member in package:
                name = member.name
                require(member.type in (tarfile.REGTYPE, tarfile.AREGTYPE)
                        and member.sparse is None and not member.linkname and name not in seen
                        and name in data["files"] and member.size == data["file_sizes"][name],
                        "归档含非普通文件、重复文件、未登记文件或长度不匹配。")
                dest = target / name
                dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with package.extractfile(member) as stream:
                    write_verified(stream, dest, member.size, data["files"][name])
                seen.add(name)
            buf.seek(package.offset)
            while True:
                chunk = buf.read(MIB)
                if not chunk:
                    break
                require(not chunk.strip(b"\x00"), "归档尾部含未登记内容。")
    require(seen == data["files"].keys(), "归档有文件缺失。")
    validate_magpie_lock(target)


def validate_magpie_lock(target):
    lock = json.loads((target / "deploy/magpie-release.lock").read_bytes())
    asset = lock["assets"]["linux-x86_64"]
    require(asset["sha256"] == MAGPIE_SHA and asset["url"] == MAGPIE, "制品内 Magpie 锁与签名不符。")


def acquire(args, tmp):
    source = args.source if args.source else physical(args.offline)
    prefix = f"/install/v1/{args.version}"
    with fetch(source, prefix + "/manifest.json") as stream:
        raw = stream.read(MIB + 1)
    with fetch(source, prefix + "/manifest.sig") as stream:
        signature = stream.read(65)
    with local_file(args.key) as stream:
        pem = stream.read(2048)
    verify_signature(raw, signature, pem, args.key_sha256, tmp)
    metadata = inspect(raw, args.version, datetime.now(timezone.utc))
    archive = tmp / "package.tar.gz"
    with fetch(source, f"/install/v1/blobs/{metadata['archive_sha256']}.tar.gz") as stream:
        write_verified(stream, archive, metadata["archive_size"], metadata["archive_sha256"])
    unpack(archive, tmp / "app", metadata)
    return metadata


@contextmanager
def snapshot_file(root, name, maximum):
    # Walk the physical tree by descriptors; reject links and special files before reading.
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        parts = root.parts[1:] + tuple(name.split("/"))
        for i, part in enumerate(parts, start=1):
            last = i == len(parts)
            next_fd = os.open(part, os.O_RDONLY | os.O_NOFOLLOW |
                              (os.O_NONBLOCK if last else os.O_DIRECTORY), dir_fd=fd)
            os.close(fd)
            fd = next_fd
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= maximum,
                "快照文件并非独立普通文件或超出长度限制。")
        with os.fdopen(os.dup(fd), "rb") as stream:
            yield stream
    finally:
        os.close(fd)


class FrontendEntries(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts = set()

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "script" and attributes.get("type") == "module" and attributes.get("src"):
            self.scripts.add(attributes["src"])


# Independent bootstrap: stdlib only, no checkout imports or user-supplied download hosts.
REPOSITORY = "Frankly666/pivot"
REPOSITORY_ID = 1487027785
SOURCE_LIMIT = 1040 * MIB
STABLE_REQUIRED = SOURCE_REQUIRED | frozenset({
    "deploy/release_service.py", "deploy/prepare_github_update_profile.py", "deploy/initialize_github_update.py",
})
CDN = "release-assets.githubusercontent.com"
_TLS_LOCK = Lock()


def _default_tls_context():
    with _TLS_LOCK:
        keylog = os.environ.pop("SSLKEYLOGFILE", None)
        try:
            return ssl.create_default_context()
        finally:
            if keylog is not None:
                os.environ["SSLKEYLOGFILE"] = keylog


def _object(items):
    obj = {}
    for key, value in items:
        require(key not in obj, "GitHub 元数据含重复字段。")
        obj[key] = value
    return obj


def _host_read_token():
    """Host-local credential only. Never infer a publisher credential from another account."""
    directory = os.environ.get("CREDENTIALS_DIRECTORY")
    if directory and (Path(directory) / "pivot-github").exists():
        path = Path(directory) / "pivot-github"
    elif os.geteuid() == 0:
        directory = None
        path = GITHUB_READ_TOKEN
    else:
        return None
    try:
        with regular(path, admin=not directory, maximum=4096) as (fd, _):
            # systemd may expose a root-owned 0440 file with a read ACL for this unit.
            mode = stat.S_IMODE(os.fstat(fd).st_mode)
            require(mode in (0o400, 0o600) or (directory and mode == 0o440),
                    "GitHub 只读凭据需要私有权限。")
            raw = os.read(fd, 4097).strip()
    except FileNotFoundError:
        return None
    require(20 <= len(raw) <= 4096 and all(33 <= b <= 126 for b in raw), "GitHub 只读凭据格式无效。")
    return raw.decode("ascii")


@contextmanager
def _official(host, path):
    require(host in ("api.github.com", "github.com", CDN) and path.startswith("/")
            and not path.startswith("//"), "不支持的 GitHub 来源。")
    context = _default_tls_context()
    conn = http.client.HTTPSConnection(host, timeout=20, context=context)
    try:
        headers = {"User-Agent": "Pivot-Linux-Installer", "Accept-Encoding": "identity"}
        if host == "api.github.com":
            token = _host_read_token() or os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
            if token is not None:
                token = token.strip()
                require(type(token) is str and 20 <= len(token) <= 4096
                        and all(33 <= ord(char) <= 126 for char in token),
                        "GitHub 凭据格式无效。")
                headers["Authorization"] = "Bearer " + token
        conn.request("GET", path, headers=headers)
        with conn.getresponse() as reply:
            require(reply.headers.get_all("Content-Encoding", []) in ([], ["identity"]),
                    "GitHub 返回不支持的编码。")
            yield reply
    finally:
        conn.close()


class Throttled(Blocked):
    def __init__(self, reply):
        headers = getattr(reply, "headers", None) or {}

        def header(name):
            value = headers.get(name)
            if value is None and isinstance(headers, dict):
                for key, item in headers.items():
                    if str(key).lower() == name.lower():
                        return item
            return value or ""

        retry = str(header("Retry-After"))
        reset = str(header("x-ratelimit-reset"))
        seconds = int(retry) if matches(r"[0-9]{1,8}", retry) else None
        reset_at = None
        if matches(r"[0-9]{1,12}", reset):
            epoch = int(reset)
            remaining = epoch - int(datetime.now(timezone.utc).timestamp())
            if remaining > 0:
                if seconds is None or remaining >= seconds:
                    reset_at = datetime.fromtimestamp(epoch, timezone.utc)
                    seconds = remaining
        self.seconds = min(seconds, 86400) if seconds is not None else 3600
        wait = max(1, ((seconds if seconds is not None else 3600) + 59) // 60)
        if reset_at is not None:
            when = reset_at.strftime("%Y-%m-%dT%H:%M:%SZ")
            super().__init__(f"GitHub 已限流；{when} 后可重试（约 {wait} 分钟）。不会切换来源。")
        else:
            super().__init__(f"GitHub 已限流；请约 {wait} 分钟后重试。不会切换来源。")


def _metadata(path):
    with _official("api.github.com", f"/repos/{REPOSITORY}" + path) as reply:
        if reply.status == 401 or (reply.status == 403 and reply.headers.get("x-ratelimit-remaining") not in ("0", None)
                                   and not reply.headers.get("Retry-After")):
            raise Blocked("GitHub 拒绝读取发行信息，请检查本机只读访问权限。")
        if reply.status in (403, 429):
            raise Throttled(reply)
        require(reply.status == 200, f"无法读取原仓正式发行记录（HTTP {reply.status}）；未切换来源。")
        raw = reply.read(MIB + 1)
    require(len(raw) <= MIB, "GitHub 元数据过大。")
    obj = json.loads(raw, object_pairs_hook=_object)
    require(type(obj) is dict, "无效的 GitHub 元数据。")
    return obj


NATIVE = "github-immutable-v1"
WORKFLOW = REPOSITORY + "/.github/workflows/tag-candidate.yml"
INDEX, BUNDLE = "pivot-release.json", "pivot-release.jsonl"
NATIVE_TIME = "9999-12-31T23:59:59Z"
ACCEPTANCE_MARKER = Path("/etc/pivot2-acceptance/isolated")
ACCEPTANCE_MARKER_DATA = b"pivot2-isolated-acceptance-v1\n"
SLOT_ROOTS = frozenset("pivot_app pivot_ai pivot_ledger pivot_loop pivot_tools pivot_im".split())
NATIVE_FIELDS = frozenset("""
v source repository repository_id tag commit tree version sequence source_name source_sha256
source_size manifest compat foundation notes
""".split())


COLD = "github-foundation-only-v1"
COLD_FIELDS = (NATIVE_FIELDS - {"manifest", "compat", "notes"}) | {
    "previous_index_sha256", "schema", "worker_protocol", "published_at", "run_id", "run_attempt",
}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def native_mode(args):
    return bool(getattr(args, "github_stable", False)
                or getattr(args, "github_candidate", None) is not None)


def check_candidate_acceptance(args):
    source = getattr(args, "github_candidate", None)
    run_id = getattr(args, "candidate_run_id", None)
    require((source is None and run_id is None) or (source is not None and number(run_id, 2**53 - 1)),
            "仅隔离候选必须同时指定 --candidate-run-id。")
    if source is None:
        return "未使用隔离候选模式"
    require(args.mode == "intranet-http" and os.geteuid() == 0,
            "GitHub 候选只允许在隔离 systemd 主机上以 root 做验收；不会进入正式安装路径。")
    marker = ACCEPTANCE_MARKER
    try:
        with regular(marker, admin=True, maximum=256) as (fd, _):
            data = os.read(fd, 257)
    except FileNotFoundError:
        raise Blocked(f"缺少隔离验收标记 {marker}；拒绝在非验收主机使用未发布候选。") from None
    except Blocked as exc:
        raise Blocked(f"隔离验收标记不可信：{exc}") from None
    require(data == ACCEPTANCE_MARKER_DATA,
            "隔离验收标记内容不符；拒绝在非验收主机使用未发布候选。")
    path = physical(Path(source))
    try:
        info = path.lstat()
    except OSError:
        raise Blocked(f"GitHub 候选目录不存在或不可读取：{path}") from None
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
            "GitHub 候选目录必须由 root 管理、不可被其他账号改写，且不能是链接。")
    return f"{path}（隔离验收专用；不会登记正式更新槽）"


def verify_attestation(policy, raw, proof, commit, tag):
    """Only pinned offline gh verifies the exact index. Neither secrets nor the user's gh config are used."""
    require(0 < len(raw) <= MIB and 0 < len(proof) <= 2*MIB and len(proof.splitlines()) == 1
            and matches(r"v" + VERSION, tag) and matches(r"[a-f0-9]{40}", commit), "发布证明格式无效。")
    with tempfile.TemporaryDirectory(prefix=".pivot-proof-") as d:
        home = Path(d)
        (home / INDEX).write_bytes(raw)
        (home / BUNDLE).write_bytes(proof)
        # Only this installer's transient downloads may live under a private
        # user directory. Externally supplied and installed paths stay admin-only.
        admin = getattr(policy, "_managed_verifiers", False) is not True
        with regular(policy.trusted_root, admin=admin, maximum=2*MIB) as (fd, info):
            data = os.read(fd, 2*MIB + 1)
            require(sha(data) == info["sha256"] == policy.trusted_root_sha256, "受信根摘要不符。")
            (home / "roots.jsonl").write_bytes(data)
        with regular(policy.gh, admin=admin, maximum=256*MIB) as (fd, info):
            require(info["sha256"] == policy.gh_sha256, "GitHub 验证器摘要不符。")
            argv = [str(policy.gh), "attestation", "verify", INDEX, "--repo", REPOSITORY,
                    "--bundle", BUNDLE, "--custom-trusted-root", "roots.jsonl",
                    "--signer-workflow", WORKFLOW, "--source-ref", "refs/tags/" + tag,
                    "--source-digest", commit, "--signer-digest", commit,
                    "--deny-self-hosted-runners", "--format", "json"]
            result = subprocess.run(argv, cwd=home, executable=f"/proc/self/fd/{fd}", pass_fds=(fd,),
                                    stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, timeout=30, env=dict(ENV, HOME=d, GH_CONFIG_DIR=d,
                                    GH_HOST="github.com", GH_NO_UPDATE_NOTIFIER="1", GH_PROMPT_DISABLED="1"))
    require(result.returncode == 0 and 0 < len(result.stdout) <= 4*MIB, "GitHub 构建证明验证失败。")
    output = json.loads(result.stdout, object_pairs_hook=_object)
    require(type(output) is list and len(output) == 1, "需要唯一有效的构建证明。")
    verified = output[0]["verificationResult"]
    cert = verified["signature"]["certificate"]
    statement = verified["statement"]
    require(cert["issuer"] == "https://token.actions.githubusercontent.com"
            and cert["runnerEnvironment"] == "github-hosted" and cert["buildSignerDigest"] == commit
            and cert.get("githubWorkflowTrigger", "push") == "push"
            and cert["sourceRepositoryIdentifier"] == str(REPOSITORY_ID)
            and cert["sourceRepositoryURI"] == "https://github.com/" + REPOSITORY
            and cert["sourceRepositoryRef"] == "refs/tags/" + tag and cert["sourceRepositoryDigest"] == commit
            and cert["buildSignerURI"] == "https://github.com/" + WORKFLOW + "@refs/tags/" + tag
            and verified["verifiedTimestamps"] and statement["predicateType"] == "https://slsa.dev/provenance/v1"
            and len(statement["subject"]) == 1 and statement["subject"][0]["name"] == INDEX
            and statement["subject"][0]["digest"]["sha256"] == sha(raw),
            "发行证明不属于原仓、批准工作流、本次标签或提交。")
    return statement


CANDIDATE_RUN_PAGE_SIZE = 50
CANDIDATE_RUN_LIMIT = 10000


def candidate_workflow_runs(metadata, tag):
    """Enumerate every push run of the candidate workflow before selecting this tag."""
    require(matches("v" + VERSION, tag), "候选标签格式无效。")
    endpoint = (f"/actions/workflows/tag-candidate.yml/runs?event=push"
                f"&per_page={CANDIDATE_RUN_PAGE_SIZE}")
    def page(index):
        reply = metadata(endpoint + f"&page={index}")
        require(type(reply) is dict and number(reply.get("total_count"), CANDIDATE_RUN_LIMIT, 0)
                and type(reply.get("workflow_runs")) is list,
                "Actions 运行列表分页不完整。")
        return reply
    first = page(1)
    total = first["total_count"]
    require(0 < total, "同一标签没有可批准的 Actions 构建。")
    pages = (total + CANDIDATE_RUN_PAGE_SIZE - 1) // CANDIDATE_RUN_PAGE_SIZE
    runs = []
    for index in range(1, pages + 1):
        reply = first if index == 1 else page(index)
        expected = (CANDIDATE_RUN_PAGE_SIZE if index < pages
                    else total - CANDIDATE_RUN_PAGE_SIZE * (index - 1))
        require(reply["total_count"] == total and len(reply["workflow_runs"]) == expected,
                "Actions 运行列表分页缺页或长度不符。")
        for item in reply["workflow_runs"]:
            require(type(item) is dict and number(item.get("id"), 2**53 - 1)
                    and item.get("event") == "push"
                    and item.get("path") == ".github/workflows/tag-candidate.yml"
                    and type(item.get("head_branch")) is str,
                    "Actions 运行列表包含不匹配的构建记录。")
            runs.append(item)
    require(len(runs) == total and len({item["id"] for item in runs}) == total,
            "Actions 运行列表分页重复或缺页。")
    return [item for item in runs if item["head_branch"] == tag]


def current_candidate_run(metadata, run_id, tag, commit, *, listing=None):
    """Acceptance only: never use a historical /attempts/N success as current approval."""
    require(number(run_id, 2**53 - 1), "缺少独立批准的 Actions run ID。")
    # GitHubReads rejects query URLs; without an explicit paginated reader,
    # use the bootstrap's pinned public API reader for the run listing.
    runs = candidate_workflow_runs(_metadata if listing is None else listing, tag)
    require(len(runs) == 1 and runs[0]["id"] == run_id,
            "同一标签的 Actions 构建批次不唯一或不是独立批准的运行。")
    run = metadata(f"/actions/runs/{run_id}")
    require(type(run) is dict and type(run.get("id")) is int and run["id"] == run_id
            and number(run.get("run_attempt"), 1)
            and (run.get("head_branch"), run.get("head_sha"), run.get("path"), run.get("event"),
                 run.get("status"), run.get("conclusion"), (run.get("repository") or {}).get("id")) ==
                (tag, commit, ".github/workflows/tag-candidate.yml", "push", "completed", "success", REPOSITORY_ID),
            "Actions 当前批次不是批准标签的首次成功构建，或已发生重跑。")
    return run


def bind_candidate_proof(statement, doc, run_id):
    require(number(run_id, 2**53 - 1), "缺少独立批准的 Actions run ID。")
    expected = f"https://github.com/{REPOSITORY}/actions/runs/{run_id}/attempts/1"
    require(statement["predicate"]["runDetails"]["metadata"]["invocationId"] == expected
            and (doc["source"] != COLD or
                 (number(doc["run_id"], 2**53 - 1) and doc["run_id"] == run_id and number(doc["run_attempt"], 1))),
            "候选证明不属于批准的首次 Actions 构建批次。")


def verified_index(policy, raw, proof, *, expected=None, candidate=False, approved_run=None):
    """Recheck at every trust transition, including the independent initial slot."""
    doc = json.loads(raw, object_pairs_hook=_object)
    cold = type(doc) is dict and doc.get("source") == COLD
    require(not cold or (candidate and getattr(policy, "github_candidate", None) is not None
                         and not getattr(policy, "github_stable", False)), "仅冷装候选不能用作正式版或更新。")
    require(type(doc) is dict and doc.keys() == (COLD_FIELDS if cold else NATIVE_FIELDS) and canonical(doc) == raw
            and number(doc["v"], 1) and doc["source"] == (COLD if cold else NATIVE) and doc["repository"] == REPOSITORY
            and type(doc["repository_id"]) is int and doc["repository_id"] == REPOSITORY_ID
            and matches(VERSION, doc["version"]) and doc["tag"] == "v" + doc["version"]
            and number(doc["sequence"], 2**53 - 1) and matches(r"[a-f0-9]{40}", doc["commit"])
            and matches(r"[a-f0-9]{40}", doc["tree"]) and number(doc["source_size"], SOURCE_LIMIT)
            and doc["source_name"] == f"pivot-{doc['version']}-linux-amd64-source.tar"
            and matches(SHA, doc["source_sha256"]), "正式发布索引格式错误。")
    if expected is not None:
        require((doc["version"], doc["commit"], doc["tree"]) == expected, "版本、提交或源码树不匹配。")
    statement = verify_attestation(policy, raw, proof, doc["commit"], doc["tag"])
    if candidate:
        bind_candidate_proof(statement, doc, approved_run)
        current_candidate_run(_metadata, approved_run, doc["tag"], doc["commit"])
    if cold:
        require(doc["sequence"] > 1 and matches(SHA, doc["previous_index_sha256"])
                and doc["schema"] == "0005" and number(doc["worker_protocol"], 1)
                and all(number(doc[k], 2**53 - 1) for k in ("run_id", "run_attempt"))
                and type(doc["foundation"]) is dict and doc["foundation"].keys() == {"v", "base_sha256"}
                and number(doc["foundation"]["v"], 1) and matches(SHA, doc["foundation"]["base_sha256"])
                and matches(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", doc["published_at"])
                and doc["published_at"] <= datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "仅冷装候选的前序、运行基础、协议或时间无效。")
        return doc
    manifest = doc["manifest"]
    require(manifest["version"] == doc["version"] and manifest["build_id"] == doc["commit"]
            and number(manifest["sequence"], 2**53 - 1) and manifest["sequence"] == doc["sequence"]
            and manifest["channel"] == "stable" and manifest["expires_at"] == NATIVE_TIME
            and manifest["os"] == "linux" and manifest["arch"] == "amd64"
            and matches(SHA, manifest["archive_sha256"]) and number(manifest["archive_size"], 512*MIB)
            and manifest["published_at"] <= datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "发行索引与更新清单冲突。")
    for name, key in (("base", "foundation"), ("compat", "compat"), ("notes", "notes")):
        require(sha(canonical(doc[key])) == manifest["files"][f"pivot_app/release_{name}.json"],
                "更新元信息与构建证明冲突。")
    return doc


def compare_projection(first, doc):
    """Both archives must represent the same overlay and the approved fixed runtime."""
    basis = {k: v for k, v in first["files"].items() if k.split("/", 1)[0] not in SLOT_ROOTS
             and not k.startswith(("frontend/dist/", "packaging/install/"))}
    overlay = {k: v for k, v in first["files"].items() if k.split("/", 1)[0] in SLOT_ROOTS
               or k.startswith("frontend/dist/")}
    meta = {"pivot_app/release_" + k + ".json" for k in ("base", "compat", "notes")}
    if doc.get("source") == COLD:
        require((first["build_id"], first["build_tree"], first["version"], first["sequence"], first["published_at"]) ==
                (doc["commit"], doc["tree"], doc["version"], doc["sequence"], doc["published_at"])
                and first["expires_at"] == NATIVE_TIME and doc["foundation"] == {"v": 1, "base_sha256": sha(canonical(basis))}
                and overlay.keys().isdisjoint(meta), "冷装快照与已证明的基础索引不一致。")
        return
    updates = doc["manifest"]["files"]
    require((first["build_id"], first["build_tree"], first["version"], first["sequence"]) ==
            (doc["commit"], doc["tree"], doc["version"], doc["sequence"])
            and first["published_at"] == doc["manifest"]["published_at"]
            and first["expires_at"] == doc["manifest"]["expires_at"]
            and doc["foundation"] == {"v": 1, "base_sha256": sha(canonical(basis))}
            and overlay.keys().isdisjoint(meta) and updates.keys() == overlay.keys() | meta
            and all(updates[k] == v for k, v in overlay.items()), "首装与更新基础或可执行内容不一致。")


def asset_ids(release):
    return tuple(sorted((a["name"], a["state"], a["size"], a["digest"], a["browser_download_url"])
                        for a in release["assets"]))


@lru_cache(maxsize=1)
def _release_target(tag, release_id):
    """Only the immutable tag binding is reusable. Latest itself is always read live."""
    repo = _metadata("")
    require(type(repo.get("id")) is int and repo["id"] == REPOSITORY_ID
            and repo.get("full_name") == REPOSITORY and repo.get("visibility") == "public"
            and repo.get("private") is False and repo.get("archived") is False,
            "仓库身份不一致。")
    ref = _metadata("/git/ref/tags/" + tag)
    obj = ref.get("object")
    require(ref.get("ref") == "refs/tags/" + tag and type(obj) is dict and obj.get("type") == "tag"
            and matches(r"[a-f0-9]{40}", obj.get("sha")), "需要精确附注标签。")
    annotation = _metadata("/git/tags/" + obj["sha"])
    target = annotation.get("object")
    require(annotation.get("sha") == obj["sha"] and annotation.get("tag") == tag
            and type(target) is dict and target.get("type") == "commit" and matches(r"[0-9a-f]{40}", target.get("sha")),
            "发布标签与独立批准的提交不一致。")
    commit_id = target["sha"]
    commit = _metadata("/git/commits/" + commit_id)
    tree = commit.get("tree")
    require(commit.get("sha") == commit_id and type(tree) is dict and matches(r"[0-9a-f]{40}", tree.get("sha")),
            "提交与批准的 Git tree 不一致。")
    return commit_id, tree["sha"]


@lru_cache(maxsize=2)
def _proof_bytes(name, url, size, checksum):
    """Cache bytes by immutable asset identity, never a verification result."""
    with _asset_stream({"name": name, "browser_download_url": url, "size": size}) as stream:
        raw = stream.read(size + 1)
    require(len(raw) == size and sha(raw) == checksum, "发行索引或证明下载不完整。")
    return raw


def _release_evidence(policy, tmp, asset):
    name, size, checksum = asset["name"], asset["size"], asset["digest"][7:]
    if getattr(policy, "source", None) == NATIVE and (UPDATE_RECEIPT / name).exists():
        # The independent updater can reuse first-boot bytes only for the identical public asset.
        with regular(UPDATE_RECEIPT / name, admin=True, maximum=2*MIB) as (fd, info):
            if info["sha256"] == checksum and info["size"] == size:
                raw = os.read(fd, size + 1)
                require(len(raw) == size and sha(raw) == checksum, "首装发行证据已改变。")
                return raw
    raw = _proof_bytes(name, asset["browser_download_url"], size, checksum)
    if getattr(policy, "github_stable", False):
        with (tmp / name).open("xb") as out:
            out.write(raw)
    return raw


def native_release(policy, tmp, release, *, expected=None):
    """Only latest non-prerelease, immutable, exactly four assets and offline verified provenance."""
    tag = release["tag_name"]
    require(matches("v" + VERSION, tag) and number(release["id"], 2**63-1), "无效的正式版标记。")
    name = f"pivot-{tag[1:]}-linux-amd64-source.tar"
    require(release.get("tag_name") == tag and release.get("immutable") is True
            and release.get("draft") is False and release.get("prerelease") is False
            and release.get("html_url") == f"https://github.com/{REPOSITORY}/releases/tag/{tag}"
            and matches(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", release.get("published_at")),
            "只接受原仓已发布且不可变的正式稳定版。")
    commit_id, tree_id = _release_target(tag, release["id"])
    assets = release.get("assets")
    require(type(assets) is list and len(assets) == 4 and all(type(a) is dict for a in assets),
            "正式版需要唯一首装、更新制品、索引和证明。")
    snapshots = [a for a in assets if a.get("name") == name]
    updates = [a for a in assets if matches(SHA + r"\.tar", a.get("name"))]
    require(len(snapshots) == len(updates) == 1, "首装或更新制品缺失或重名。")
    for asset in assets:
        require(asset.get("state") == "uploaded" and number(asset.get("size"), SOURCE_LIMIT)
                and matches("sha256:" + SHA, asset.get("digest"))
                and asset.get("browser_download_url") ==
                f"https://github.com/{REPOSITORY}/releases/download/{tag}/{asset['name']}", "制品身份异常。")
    require(updates[0]["digest"][7:] + ".tar" == updates[0]["name"] and updates[0]["size"] <= 512 * MIB,
            "更新制品名称与摘要不一致。")
    by_name = {a["name"]: a for a in assets}
    require(INDEX in by_name and BUNDLE in by_name and by_name[INDEX]["size"] <= MIB
            and by_name[BUNDLE]["size"] <= 2*MIB, "发布索引或证明缺失或过大。")
    raw, proof = (_release_evidence(policy, tmp, by_name[name]) for name in (INDEX, BUNDLE))
    doc = verified_index(policy, raw, proof, expected=(tag[1:], commit_id, tree_id))
    if expected is not None:
        require(expected == (tag[1:], commit_id, tree_id), "并非批准的当前正式版。")
    for item, prefix, src in ((snapshots[0], "source_", doc), (updates[0], "archive_", doc["manifest"])):
        require((item["size"], item["digest"]) == (src[prefix + "size"], "sha256:" + src[prefix + "sha256"]),
                "发行制品与已验索引不符。")
    return doc, raw, proof, snapshots[0], updates[0]


def native_tag(doc):
    tag, commit_id, tree_id = doc["tag"], doc["commit"], doc["tree"]
    ref = _metadata("/git/ref/tags/" + tag)
    obj = ref.get("object")
    require(ref.get("ref") == "refs/tags/" + tag and type(obj) is dict and obj.get("type") == "tag"
            and matches(r"[a-f0-9]{40}", obj.get("sha")), "需要精确的受保护附注标签。")
    annotation = _metadata("/git/tags/" + obj["sha"])
    target = annotation.get("object")
    require(annotation.get("sha") == obj["sha"] and annotation.get("tag") == tag
            and type(target) is dict and target.get("type") == "commit"
            and target.get("sha") == commit_id, "附注标签没有指向批准提交。")
    commit = _metadata("/git/commits/" + commit_id)
    tree = commit.get("tree")
    require(commit.get("sha") == commit_id and type(tree) is dict and tree.get("sha") == tree_id,
            "批准提交与 GitHub 树不一致。")


@contextmanager
def _asset_stream(asset):
    def save(reply):
        if reply.status in (403, 429):
            raise Throttled(reply)
        lengths = reply.headers.get_all("Content-Length", [])
        require(reply.status == 200 and lengths in ([], [str(asset["size"])]), "首装制品下载响应异常。")
        return reply

    with _official("github.com", urlsplit(asset["browser_download_url"]).path) as reply:
        if reply.status != 302:
            yield save(reply)
            return
        links = reply.headers.get_all("Location", [])
        require(len(links) == 1 and 0 < len(links[0]) <= 8192 and "#" not in links[0] and "\\" not in links[0]
                and all(32 < ord(c) < 127 for c in links[0]), "首装制品重定向异常。")
        url = urlsplit(links[0])
        require(url.scheme == "https" and url.netloc == CDN
                and matches(rf"/github-production-release-asset/{REPOSITORY_ID}/[A-Za-z0-9_-]{{1,128}}", url.path),
                "仅允许原仓官方 GitHub 资产域名。")
    with _official(CDN, url.path + ("?" + url.query if url.query else "")) as reply:
        yield save(reply)


def _download_stable(asset, archive):
    with _asset_stream(asset) as stream:
        write_verified(stream, archive, asset["size"], asset["digest"][7:])


def _member(stream, expected, maximum):
    # Parse one fixed-size header, never PAX/long-name/sparse descriptors, links or directories.
    block = stream.read(512)
    require(len(block) == 512 and block[257:265] == tarfile.POSIX_MAGIC, "只接受标准 USTAR 快照。")
    member = tarfile.TarInfo.frombuf(block, encoding="ascii", errors="strict")
    require(member.type == tarfile.REGTYPE and member.name == expected and not member.linkname
            and not member.mode & 0o7111 and number(member.size, maximum, 0),
            "首装快照成员异常、缺失或顺序错误。")
    return member.size


def _padding(stream, size):
    count = -size % 512
    require(stream.read(count) == bytes(count), "首装快照填充异常。")


def acquire_stable(args, tmp):
    current = _metadata("/releases/latest")
    doc, _, _, asset, _ = native_release(args, tmp, current,
                                       expected=(args.version, args.build_commit, args.build_tree))
    archive = tmp / "github-source.tar"
    _download_stable(asset, archive)
    metadata = unpack_stable(args, tmp, doc, archive)
    latest = _metadata("/releases/latest")
    require(latest.get("id") == current["id"] and asset_ids(latest) == asset_ids(current)
            and latest.get("tag_name") == current["tag_name"] and latest.get("immutable") is True
            and latest.get("draft") is False and latest.get("prerelease") is False, "首装期间正式版发生变化。")
    return metadata


def check_cold_predecessor(args, tmp, doc):
    previous = tmp / "candidate-predecessor"
    previous.mkdir(mode=0o700)
    latest = _metadata("/releases/latest")
    old, raw, _, _, _ = native_release(args, previous, latest)
    manifest = old["manifest"]
    require(sha(raw) == doc["previous_index_sha256"] and doc["sequence"] == old["sequence"] + 1
            and doc["commit"] != old["commit"]
            and tuple(map(int, doc["version"].split("."))) > tuple(map(int, old["version"].split(".")))
            and doc["published_at"] >= manifest["published_at"]
            and (doc["foundation"], doc["schema"], doc["worker_protocol"]) !=
                (old["foundation"], manifest["schema"], manifest["worker_protocol"]),
            "仅冷装候选与不可变 Latest 的摘要、顺序或基础不符。")
    current = _metadata("/releases/latest")
    require(current.get("id") == latest["id"] and current.get("immutable") is True
            and current.get("draft") is False and current.get("prerelease") is False
            and current.get("tag_name") == latest["tag_name"] and asset_ids(current) == asset_ids(latest),
            "验收期间正式版发生变化。")


def acquire_candidate(args, tmp):
    """Acceptance-only transport for the declared asset set from one successful tag build."""
    check_candidate_acceptance(args)
    source = physical(Path(args.github_candidate))
    with regular(source / INDEX, maximum=MIB) as (fd, info):
        with os.fdopen(os.dup(fd), "rb") as stream:
            raw = stream.read(MIB + 1)
        require(len(raw) == info["size"] and sha(raw) == info["sha256"],
                "候选名录在读取期间发生变化。")
    with regular(source / BUNDLE, maximum=2 * MIB) as (fd, info):
        with os.fdopen(os.dup(fd), "rb") as stream:
            proof = stream.read(2 * MIB + 1)
        require(len(proof) == info["size"] and sha(proof) == info["sha256"],
                "候选证明在读取期间发生变化。")
    doc = verified_index(args, raw, proof, expected=(args.version, args.build_commit, args.build_tree),
                         candidate=True, approved_run=getattr(args, "candidate_run_id", None))
    assets = [(doc["source_name"], doc["source_size"], doc["source_sha256"], SOURCE_LIMIT)]
    if doc["source"] == NATIVE:
        manifest = doc["manifest"]
        assets.append((manifest["archive_sha256"] + ".tar", manifest["archive_size"], manifest["archive_sha256"], 512 * MIB))
    expected_files = {INDEX, BUNDLE} | {entry[0] for entry in assets}
    require({item.name for item in source.iterdir()} == expected_files, "候选目录缺少制品或含额外文件。")
    for name, size, checksum, limit in assets:
        with regular(source / name, maximum=limit) as (_, info):
            require((info["size"], info["sha256"]) == (size, checksum),
                    "候选制品字节与已验名录不符。")
    native_tag(doc)
    if doc["source"] == COLD:
        check_cold_predecessor(args, tmp, doc)
    (tmp / INDEX).write_bytes(raw)
    (tmp / BUNDLE).write_bytes(proof)
    archive = tmp / "github-source.tar"
    copied = hashlib.sha256()
    size = 0
    with regular(source / doc["source_name"], maximum=SOURCE_LIMIT) as (fd, _):
        with os.fdopen(os.dup(fd), "rb") as incoming, archive.open("xb") as out:
            while True:
                chunk = incoming.read(MIB)
                if not chunk:
                    break
                size += len(chunk)
                copied.update(chunk)
                out.write(chunk)
    require(size == doc["source_size"] and copied.hexdigest() == doc["source_sha256"],
            "候选首装包在复制期间发生变化。")
    content = unpack_native_content(args, tmp, doc, archive)
    current_candidate_run(_metadata, args.candidate_run_id, doc["tag"], doc["commit"])
    return content


def unpack_stable(args, tmp, doc, archive):
    require(doc.get("source") == NATIVE, "正式首装只接受四件正式制品。")
    return unpack_native_content(args, tmp, doc, archive)


def unpack_native_content(args, tmp, doc, archive, *, bootstrap=None):
    """Content checks only. Caller must first verify the exact index and its provenance."""
    with local_file(archive) as src:
        require(os.fstat(src.fileno()).st_size == doc["source_size"] <= SOURCE_LIMIT
                and stream_sha256(src) == doc["source_sha256"], "首装制品与批准索引不匹配。")
    app = tmp / "app"
    with local_file(archive) as stream:
        require(0 < os.fstat(stream.fileno()).st_size <= SOURCE_LIMIT, "正式快照超出大小限制。")
        raw = stream.read(_member(stream, "manifest.json", MIB))
        _padding(stream, len(raw))
        (tmp / "manifest.json").write_bytes(raw)
        metadata = inspect(raw, args.version, datetime.now(timezone.utc), snapshot=args, bootstrap=bootstrap)
        compare_projection(metadata, doc)
        app.mkdir(mode=0o700)
        for name, digest in sorted(metadata["files"].items()):
            expected = metadata["file_sizes"][name]
            size = _member(stream, "files/" + name, expected)
            require(size == expected, "首装快照文件长度与签名不一致。")
            dest = app / name
            dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            write_verified(stream, dest, size, digest, member_only=True)
            _padding(stream, size)
        tail = stream.read(10753)
        require(1024 <= len(tail) <= 10752 and len(tail) % 512 == 0 and not tail.strip(b"\0"),
                "首装快照尾部异常。")
    validate_snapshot(app, metadata)
    return metadata


def acquire_snapshot(args, tmp):
    source = physical(args.snapshot)
    require(source != Path("/") and source.is_dir(), "请提供已批准的本机源快照目录。")
    for name, maximum in (("manifest.json", MIB), ("manifest.sig", 64)):
        with snapshot_file(source, name, maximum) as content:
            if name == "manifest.json":
                raw = content.read(maximum + 1)
            else:
                signature = content.read(maximum + 1)
    key = physical(args.key)
    require(source not in key.parents and key != source,
            "发布公钥必须从独立已批准渠道取得，不可位于待验证快照内。")
    with local_file(key) as stream:
        pem = stream.read(2048)
    verify_signature(raw, signature, pem, args.key_sha256, tmp)
    metadata = inspect(raw, args.version, datetime.now(timezone.utc), snapshot=args)
    app = tmp / "app"
    app.mkdir(mode=0o700)
    for name, digest in metadata["files"].items():
        target = app / name
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        size = metadata["file_sizes"][name]
        with snapshot_file(source, "files/" + name, size) as stream:
            write_verified(stream, target, size, digest)
    validate_snapshot(app, metadata)
    return metadata


def validate_snapshot(app, metadata):
    validate_magpie_lock(app)
    entry = FrontendEntries()
    with (app / "frontend/dist/index.html").open(encoding="utf-8") as page:
        entry.feed(page.read(MIB + 1))
    require(entry.scripts and all(matches(r"/pivot2/assets/[A-Za-z0-9._/-]+[.]js", name)
                                  and "frontend/dist/" + name[len("/pivot2/"):] in metadata["files"]
                                  for name in entry.scripts),
            "缺少同一构建已签的前端入口，不启动占位网页。")
    if metadata["channel"] == "stable":
        def compiled(name):
            path = app / "frontend/dist" / name[len("/pivot2/"):]
            require(path.stat().st_size <= 64 * MIB, "前端入口过大。")
            data = path.read_bytes()
            return b"pivotBuild" in data and metadata["build_id"].encode() in data
        require(any(compiled(name) for name in entry.scripts), "实际前端入口未绑定本次正式提交。")
    check_wheels(app)


def verify_unpacked_tree(app, metadata):
    """Re-hash the unpacked tree after privilege change, before moving it into the install root."""
    expected = metadata["files"]
    sizes = metadata["file_sizes"]
    actual = {}
    for folder, directories, names in os.walk(app, followlinks=False):
        for directory in directories:
            path = Path(folder) / directory
            require(not path.is_symlink(), f"首装文件树含有链接目录：{path}")
        for name in names:
            path = Path(folder) / name
            info = path.lstat()
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
                    f"首装文件树含有链接或特殊文件：{path}")
            relative = str(path.relative_to(app))
            actual[relative] = (info.st_size, path_sha256(path))
    require(actual.keys() == expected.keys()
            and all(actual[name] == (sizes[name], expected[name]) for name in expected),
            "首装文件树在权限切换后发生变化。")


def magpie(args, app, size):
    # Never silently follow GitHub/CDN redirects, switch mirrors, or network-fetch in offline mode.
    require(args.magpie or not (args.offline or getattr(args, "snapshot", None)),
            "离线或内网快照模式须提供从批准来源独立取得的官方 Magpie 文件 (--magpie)，不自动联网。")
    binary = app / "bin/magpie"
    binary.parent.mkdir(mode=0o700)
    with (local_file(args.magpie) if args.magpie else fetch_locked_magpie()) as stream:
        write_verified(stream, binary, size, MAGPIE_SHA)
    binary.chmod(0o700)


@contextmanager
def regular(path, *, admin=False, maximum=128 * MIB):
    """Walk by directory FD so a symlink cannot substitute a checked parent."""
    path = Path(path)
    require(path.is_absolute() and ".." not in path.parts and path.name, "运行时必须是绝对路径。")
    owners = {0} if admin else {0, os.getuid()}
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for index, component in enumerate(path.parts[1:], start=1):
            last = index == len(path.parts) - 1
            flags = os.O_RDONLY | os.O_NOFOLLOW | (os.O_NONBLOCK if last else os.O_DIRECTORY)
            child = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            if index < len(path.parts) - 1:
                sticky = (not admin and stat.S_ISDIR(info.st_mode) and info.st_uid == 0
                          and info.st_mode & stat.S_ISVTX)
                require((info.st_uid in owners or sticky) and (not info.st_mode & 0o022 or sticky),
                        "运行路径的所有者不可信或对其他账号可写。")
            else:
                require(info.st_uid in owners, "运行路径的所有者不可信。")
        require(stat.S_ISREG(info.st_mode) and not info.st_mode & 0o6000
                and not info.st_mode & 0o022 and info.st_nlink == 1
                and 0 < info.st_size <= maximum, "运行文件不是独立受保护的普通文件。")
        with os.fdopen(os.dup(fd), "rb") as src:
            digest = stream_sha256(src)
        os.lseek(fd, 0, os.SEEK_SET)
        yield fd, {"inode": info.st_ino, "size": info.st_size, "sha256": digest}
    finally:
        os.close(fd)


def invoke(fd, exe, args, **kwargs):
    require(os.execve in os.supports_fd and Path("/proc/self/fd").is_dir(),
            "系统无法按已核验的文件描述符启动解释器。")
    return subprocess.run([str(exe), "-I", "-B", *args], executable=f"/proc/self/fd/{fd}",
                          pass_fds=(fd,), **kwargs)


def approved_python(path, expected):
    require(path and matches(SHA, expected), "请指定可信 Python 3.12 绝对路径和独立 SHA-256，不使用 PATH。")
    path = Path(path)
    require(path.is_absolute() and re.fullmatch(r"/[A-Za-z0-9_./-]+", str(path))
            and ".." not in path.parts, "Python 3.12 路径只允许安全的绝对路径字符。")
    probe = ("import json,sys,venv,ensurepip; "
             "print(json.dumps([list(sys.version_info[:2]),sys.executable,sys.prefix,sys.base_prefix]))")
    try:
        with regular(path) as (fd, binary):
            require(binary["sha256"] == expected, "Python 3.12 与批准的 SHA-256 不符。")
            outcome = invoke(fd, path, ["-c", probe], env=ENV, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, timeout=15)
    except FileNotFoundError:
        raise Blocked(f"指定的 Python 3.12 不存在：{path}") from None
    except Blocked:
        raise
    except (OSError, subprocess.SubprocessError):
        raise Blocked("Python 3.12 路径不可用；须为管理员安装、无链接的原生绝对路径，且能执行隔离探测。") from None
    require(outcome.returncode == 0, "需要完整可信的 Python 3.12、venv 和 pip。")
    version, exe, prefix, base_prefix = json.loads(outcome.stdout)
    require(version == [3, 12] and exe == str(path) and prefix == base_prefix == str(path.parent.parent),
            "需要原生 Python 3.12；拒绝其他版本、转发器或嵌套环境。")
    return {"source": str(path), "base_prefix": base_prefix, "base": binary}


def runtime_seal(base, source, *, bootstrap_sha256=None):
    target = base / "runtime"
    with regular(target / "bin/python") as (_, binary), regular(target / "pyvenv.cfg", maximum=65536) as (fd, cfg):
        require(binary["sha256"] == source["base"]["sha256"], "私有解释器与批准的基础解释器不一致。")
        rows = [line.split(" = ", 1) for line in os.read(fd, cfg["size"]).decode().splitlines()]
        settings = dict(rows)
        require(len(settings) == len(rows) and settings.get("home") == str(Path(source["source"]).parent)
                and settings.get("include-system-site-packages") == "false"
                and settings.get("executable") == source["source"], "venv 基础路径或系统包隔离不匹配。")
    if bootstrap_sha256 is None:
        bootstrap_sha256 = sha(Path(__file__).read_bytes())
    require(matches(SHA, bootstrap_sha256), "启动保护程序摘要无效。")
    return dict(source, binary=binary, cfg=cfg, bootstrap=bootstrap_sha256)


@contextmanager
def approved_runtime(base, seal):
    with regular(seal["source"]) as (_, source), regular(base / "runtime/pyvenv.cfg", maximum=65536) as (_, cfg), \
            regular(base / "runtime/bin/python") as (fd, target):
        require(source == seal["base"] and cfg == seal["cfg"] and target == seal["binary"],
                "解释器或配置已被替换，拒绝使用系统解释器兜底。")
        yield fd


PREFIX_CHECK = """
import sys
from pathlib import Path
base, prefix = sys.argv[1:3]
runtime = Path(base) / 'runtime'
if not (sys.version_info[:2] == (3, 12) and sys.executable == str(runtime / 'bin/python')
        and sys.prefix == str(runtime) and sys.base_prefix == prefix and sys.flags.isolated
        and str(runtime / 'lib/python3.12/site-packages') in sys.path):
    raise SystemExit('运行时身份不一致。')
"""
DISPATCH = PREFIX_CHECK + """
import runpy
script = str(Path(base) / 'app/deploy/cloud_service.py')
sys.argv = [script, *sys.argv[3:]]
runpy.run_path(script, run_name='__main__')
"""


def activate(base, pin, action, *, provisioning=False, managed=None, bootstrap_sha256=None):
    require(os.geteuid() != 0 and matches(SHA, pin) and os.execve in os.supports_fd, "服务身份或完整性参数错误。")
    if not provisioning:
        require(action in ("start", "ready"), "未授权的启动操作。")
        with regular(Path(__file__), admin=True, maximum=MIB) as (_, guard):
            require(guard["sha256"] == sha(Path(__file__).read_bytes()), "启动保护程序不一致。")
    with regular(base / "runtime.seal", maximum=65536) as (fd, info):
        require(info["sha256"] == pin, "服务单元与运行时绑定不一致。")
        seal = json.loads(os.read(fd, info["size"]))
    if provisioning and bootstrap_sha256 is not None:
        require(matches(SHA, bootstrap_sha256), "启动保护程序摘要无效。")
        actual_bootstrap = bootstrap_sha256
    else:
        actual_bootstrap = sha(Path(__file__).read_bytes())
    require(actual_bootstrap == seal["bootstrap"], "请使用本次审核的启动保护程序。")
    python = base / "runtime/bin/python"
    env = dict(ENV, HOME=str(base))
    if "installation_sha256" in seal:
        with regular(base / "installation.json", maximum=65536) as (_, record):
            require(record["sha256"] == seal["installation_sha256"], "受审入站配置已改变。")
        env["PIVOT_REVIEWED_INSTALLATION_SHA256"] = seal["installation_sha256"]
    args = ["-c", DISPATCH, str(base), seal["base_prefix"], action]
    if managed:
        path, expected = managed
        require(not provisioning and matches(SHA, expected), "管理员更新入口未固定。")
        with regular(Path(path), admin=True, maximum=MIB) as (_, record):
            require(record["sha256"] == expected, "管理员更新配置已改变。")
        args.extend(("--web-update", path, expected))
    with approved_runtime(base, seal) as fd:
        if provisioning:
            require(action == "provision", "首次安装阶段不启动正式服务。")
            result = invoke(fd, python, [*args, pin], cwd=base, env=env)
            require(result.returncode == 0, "服务初始化失败。")
        else:
            os.execve(fd, [str(python), "-I", "-B", *args], env)


class Preflight:
    """Collect independent read-only checks so one run reports every blocker."""

    def __init__(self):
        self.rows = []
        self.values = {}

    def run(self, label, action, describe=None):
        try:
            value = action()
        except Planned as exc:
            self.rows.append(("PLAN", label, str(exc)))
            return None
        except (Blocked, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            if isinstance(exc, FileNotFoundError) and exc.filename:
                message = f"文件不存在：{exc.filename}"
            else:
                message = str(exc) or type(exc).__name__
            self.rows.append(("BLOCKED", label, message))
            return None
        self.values[label] = value
        if describe is not None:
            detail = describe(value)
        elif value is None:
            detail = "已通过"
        else:
            detail = str(value)
        self.rows.append(("PASS", label, detail))
        return value

    @property
    def blocked(self):
        return sum(status == "BLOCKED" for status, _, _ in self.rows)

    def require_ready(self):
        failures = [(label, detail) for status, label, detail in self.rows if status == "BLOCKED"]
        plans = [(label, detail) for status, label, detail in self.rows if status == "PLAN"]
        if failures or plans:
            lines = []
            if failures:
                lines.append(f"主机预检有 {len(failures)} 项阻塞：")
                lines.extend(f"[BLOCKED] {label}：{detail}" for label, detail in failures)
            if plans:
                lines.append(f"主机仍有 {len(plans)} 项待自动补齐：")
                lines.extend(f"[PLAN] {label}：{detail}" for label, detail in plans)
            raise Blocked("\n".join(lines))

    def require_no_blockers(self, heading="安装前主机检查"):
        failures = [(label, detail) for status, label, detail in self.rows if status == "BLOCKED"]
        if failures:
            lines = [f"{heading}有 {len(failures)} 项硬阻塞："]
            lines.extend(f"[BLOCKED] {label}：{detail}" for label, detail in failures)
            raise Blocked("\n".join(lines))

    def show(self):
        for status, label, detail in self.rows:
            print(f"[{status}] {label}：{detail}", flush=True)


def check_deps(args, app):
    python = check_runtime_deps(args)
    check_wheels(app)
    return python


def check_runtime_deps(args):
    python = approved_python(args.python, args.python_sha256)
    check_postgres(args)
    return python


def check_postgres(args):
    pg = getattr(args, "pg_bin", None)
    if pg is None:
        return {"bundled": str(BUNDLED_PG_BIN)}
    pg = physical(pg)
    for name in ("postgres", "initdb"):
        path = pg / name
        require(Path("/proc/self/fd").is_dir(), "系统无法从已核验的文件描述符启动 PostgreSQL 16。")
        try:
            with regular(path, admin=True) as (fd, _):
                require(os.fstat(fd).st_mode & 0o111, f"PostgreSQL 16 的 {name} 不可执行，请检查 --pg-bin。")
                result = subprocess.run([str(path), "--version"], executable=f"/proc/self/fd/{fd}",
                                        pass_fds=(fd,), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        timeout=10, env=ENV)
        except FileNotFoundError:
            raise Blocked(f"缺少 PostgreSQL 16 的 {name}，请指定 --pg-bin。") from None
        except Blocked as exc:
            raise Blocked(f"PostgreSQL 16 的 {name} 未通过受保护路径校验：{exc}") from None
        except OSError:
            raise Blocked(f"无法执行受保护的 PostgreSQL 16 {name}；须为管理员安装的非链接绝对路径。") from None
        require(result.returncode == 0 and result.stdout.startswith(f"{name} (PostgreSQL) 16.".encode()),
                f"需要 PostgreSQL 16 的 {name}，不会修改已有数据库。")


def check_wheels(app):
    wheels = app / "wheelhouse"
    lock = wheels / "requirements.txt"
    require(lock.is_file() and lock.stat().st_size <= MIB, "制品缺少已锁定的依赖，不会从 PyPI 临时下载。")
    hashes = []
    for line in lock.read_text(encoding="ascii").splitlines():
        m = re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*==[a-zA-Z0-9.!+_-]+ --hash=sha256:(" + SHA + ")", line)
        require(m, "依赖锁行不是精确版本与唯一 SHA。")
        hashes.append(m[1])
    actual = []
    for wheel in wheels.glob("*.whl"):
        with wheel.open("rb") as stream:
            actual.append(stream_sha256(stream))
    require(hashes and sorted(hashes) == sorted(actual), "受信依赖与锁不一致。")


def prepare_runtime(source, base, *, installation_sha256=None, bootstrap_sha256=None):
    venv = base / "runtime"
    wheels = base / "app/wheelhouse"
    env = dict(ENV, HOME=str(base), PIP_CONFIG_FILE=os.devnull)
    options = dict(cwd=base, timeout=300, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with regular(source["source"]) as (fd, verified):
        require(verified == source["base"], "基础解释器在预检后已改变。")
        made = invoke(fd, source["source"], ["-m", "venv", "--copies", venv], **options)
        require(made.returncode == 0, "创建独立 venv 失败。")
    seal = runtime_seal(base, source, bootstrap_sha256=bootstrap_sha256)
    for args in (
        ["-c", PREFIX_CHECK, str(base), source["base_prefix"]],
        ["-m", "pip", "--isolated", "install", "--disable-pip-version-check", "--no-cache-dir",
         "--no-index", "--no-compile", "--only-binary=:all:", "--require-hashes",
         "--find-links", wheels, "-r", wheels / "requirements.txt"],
        ["-m", "pip", "--isolated", "check"],
        ["-c", PREFIX_CHECK + """
import importlib
for name in ('alembic','anthropic','fastapi','httpx','psycopg','sqlalchemy','uvicorn','websockets','yaml'):
    if not Path(importlib.import_module(name).__file__).resolve().is_relative_to(runtime):
        raise SystemExit('依赖没有从本次 venv 加载。')
""", str(base), source["base_prefix"]],
    ):
        with approved_runtime(base, seal) as fd:
            result = invoke(fd, venv / "bin/python", args, **options)
            require(result.returncode == 0, "隔离运行时或离线依赖安装失败；未启动服务。")
    if installation_sha256 is not None:
        require(matches(SHA, installation_sha256), "缺少管理员待核的入站配置摘要。")
        seal["installation_sha256"] = installation_sha256
    encoded = json.dumps(seal, sort_keys=True, separators=(",", ":")).encode()
    (base / "runtime.seal").write_bytes(encoded)
    return sha(encoded)


def verify_bundled_postgres(base):
    folder = base / BUNDLED_PG_BIN
    for name in ("postgres", "initdb", "psql"):
        path = folder / name
        try:
            with regular(path) as (fd, _):
                os.fchmod(fd, 0o700)
                result = subprocess.run([str(path), "--version"], executable=f"/proc/self/fd/{fd}",
                                        pass_fds=(fd,), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        timeout=10, env=dict(ENV))
        except (Blocked, OSError):
            raise Blocked(f"签名依赖中没有可用的内置 PostgreSQL 16 {name}；未安装系统数据库。") from None
        require(result.returncode == 0 and result.stdout.startswith(f"{name} (PostgreSQL) 16.".encode()),
                f"签名依赖内置的 PostgreSQL 主版本不是 16（{name}）。")
    return folder


def pgserver_bin():
    return PG_HOME / "pgserver/pginstall/bin"


def pg_home_present():
    return PG_HOME.exists() or PG_HOME.is_symlink()


def _postgres_tools_ready(folder):
    probe = argparse.Namespace(pg_bin=folder)
    try:
        check_postgres(probe)
    except Blocked:
        return False
    path = folder / "psql"
    try:
        with regular(path, admin=True) as (fd, _):
            result = subprocess.run([str(path), "--version"], executable=f"/proc/self/fd/{fd}",
                                    pass_fds=(fd,), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    timeout=10, env=dict(ENV))
    except (Blocked, OSError):
        return False
    return result.returncode == 0 and result.stdout.startswith(b"psql (PostgreSQL) 16.")


def _lock_pg_tree(root):
    for dirpath, _dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        require(not current.is_symlink(), "PostgreSQL 安装目录出现符号链接，已拒绝。")
        os.chown(current, 0, 0, follow_symlinks=False)
        current.chmod(0o755)
        for name in filenames:
            path = current / name
            info = path.lstat()
            require(stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode),
                    "PostgreSQL 安装文件不是普通文件，已拒绝。")
            os.chown(path, 0, 0, follow_symlinks=False)
            path.chmod(0o755 if info.st_mode & 0o111 else 0o644)


@contextmanager
def _pypi_wheel(path):
    """Download one hash-pinned wheel from files.pythonhosted.org. No redirects."""
    require(path.startswith("/packages/") and ".." not in path.split("/") and path.endswith(".whl"),
            "未批准的 PostgreSQL 组件地址。")
    context = ssl.create_default_context()
    connection = http.client.HTTPSConnection("files.pythonhosted.org", timeout=60, context=context)
    try:
        connection.request("GET", path, headers={"Accept-Encoding": "identity",
                                                 "User-Agent": "Pivot-Linux-Installer"})
        with connection.getresponse() as reply:
            require(reply.status == 200 and not reply.headers.get_all("Location")
                    and reply.getheader("Content-Encoding", "identity") == "identity",
                    f"锁定的 PostgreSQL 组件下载失败（HTTP {reply.status}）。")
            yield reply
    finally:
        connection.close()


def provision_postgres(python):
    """Install pinned pgserver beside the product runtime so the release foundation stays unchanged."""
    require(os.geteuid() == 0, "安装锁定的 PostgreSQL 16 需要 root 特权准备阶段。")
    folder = pgserver_bin()
    if PG_HOME.exists() or PG_HOME.is_symlink():
        require(PG_HOME.is_dir() and not PG_HOME.is_symlink() and _postgres_tools_ready(folder),
                f"{PG_HOME} 已存在但不是可用的锁定 PostgreSQL 16；不会覆盖。")
        return folder
    secure_mkdirs(PG_HOME.parent)
    source = physical(Path(python["source"]))
    with tempfile.TemporaryDirectory(prefix=".pivot-pg-", dir=str(PG_HOME.parent)) as raw:
        work = Path(raw)
        wheels = work / "wheels"
        wheels.mkdir(mode=0o700)
        lines = []
        for name, version, digest, size, wheel_path in PG_WHEELS:
            target = wheels / Path(wheel_path).name
            with _pypi_wheel(wheel_path) as stream:
                write_verified(stream, target, size, digest)
            lines.append(f"{name}=={version} --hash=sha256:{digest}")
        lock = work / "requirements.txt"
        lock.write_text("\n".join(lines) + "\n", encoding="ascii")
        staging = work / "site"
        staging.mkdir(mode=0o700)
        with install_workdir() as home:
            env = dict(ENV, HOME=str(home), PIP_CONFIG_FILE=os.devnull,
                       XDG_CACHE_HOME=str(home / "cache"), PYTHONDONTWRITEBYTECODE="1")
            with regular(source, admin=True) as (fd, _):
                installed = invoke(
                    fd, source,
                    ["-m", "pip", "--isolated", "install", "--disable-pip-version-check",
                     "--no-cache-dir", "--no-index", "--no-compile", "--only-binary=:all:",
                     "--require-hashes", "--no-deps", "--find-links", str(wheels),
                     "--target", str(staging), "-r", str(lock)],
                    env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
        require(installed.returncode == 0, "锁定的 PostgreSQL 16 组件安装失败；未改动产品运行时。")
        _lock_pg_tree(staging)
        require(not PG_HOME.exists() and not PG_HOME.is_symlink(),
                f"{PG_HOME} 在安装期间被占用；不会覆盖。")
        os.rename(staging, PG_HOME)
    try:
        require(_postgres_tools_ready(folder), "安装后的 PostgreSQL 16 未能通过版本核验。")
    except BaseException:
        failed = PG_HOME.with_name(PG_HOME.name + ".invalid-" + os.urandom(6).hex())
        try:
            os.rename(PG_HOME, failed)
        except OSError:
            pass
        raise
    return folder


def check_platform():
    require(sys.platform == "linux" and platform.machine() == "x86_64", "本候选仅支持 Linux x86_64。")
    return "Linux x86_64"


def check_service_account():
    uid, gid = os.geteuid(), os.getegid()
    if uid == 0:
        return "root 仅执行受信的特权准备；安装载荷前会永久降权至专用非 root 服务账号"
    if gid == 0:
        raise Blocked(f"当前账号是 UID {uid} / GID 0，不能作为非 root 服务身份。")
    try:
        name = pwd.getpwuid(uid).pw_name
    except KeyError:
        name = str(uid)
    return f"{name} (UID {uid}, GID {gid})"


def uses_update_slot(args):
    return getattr(args, "github_stable", False) is True and args.mode == "intranet-http"


def host_glibc():
    value = None
    try:
        value = os.confstr("CS_GNU_LIBC_VERSION")
    except (AttributeError, OSError, ValueError):
        pass
    if not value:
        name, version = platform.libc_ver()
        if name == "glibc" and version:
            value = f"glibc {version}"
    match = re.fullmatch(r"glibc\s+([0-9]{1,4})\.([0-9]{1,4})", str(value or ""))
    require(match is not None, "未检测到 glibc；本正式版的内置 Python 与签名依赖需要 Linux glibc x86_64。")
    return tuple(int(part) for part in match.groups())


def check_runtime_compatibility():
    actual = host_glibc()
    require(actual >= RUNTIME_GLIBC,
            f"签名依赖需要 glibc {RUNTIME_GLIBC[0]}.{RUNTIME_GLIBC[1]} 或更高，当前为 "
            f"{actual[0]}.{actual[1]}；安装器不能在运行中的系统替换 glibc，请改用满足要求的 Linux x86_64 服务器。")
    return f"glibc {actual[0]}.{actual[1]}（满足 >= {RUNTIME_GLIBC[0]}.{RUNTIME_GLIBC[1]}）"


def runtime_service_account():
    uid, gid = os.geteuid(), os.getegid()
    require(uid != 0 and gid != 0, "应用和安装载荷拒绝以 root 身份运行。")
    try:
        account = pwd.getpwuid(uid)
    except KeyError:
        raise Blocked(f"UID {uid} 不是专用服务账号。") from None
    return account


def check_install_root(args):
    root = args.root
    require(root is not None and root.is_absolute() and str(root) != "/"
            and matches(r"/[A-Za-z0-9_./-]+", str(root)), "安装路径须为绝对路径，只允许字母、数字、点、短线、下划线和斜线。")
    physical(root)
    if getattr(args, "_prepared_root", False):
        info = root.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and info.st_gid == os.getegid()
                and stat.S_IMODE(info.st_mode) == 0o700 and not any(root.iterdir()),
                "特权阶段准备的空安装根已被改变，拒绝继续。")
        return f"{root}（由特权阶段创建并交给服务账号的空私有目录）"
    require(not root.exists() and not root.is_symlink(),
            "目标目录已存在，不能覆盖或重装。请检查现有安装状态，并使用全新的私有安装根。")
    marker = root.parent
    while not marker.exists() and not marker.is_symlink():
        marker = marker.parent
    try:
        info = marker.lstat()
    except OSError:
        raise Blocked(f"无法检查安装根的现有上级目录：{marker}。") from None
    require(stat.S_ISDIR(info.st_mode) and not stat.S_ISLNK(info.st_mode)
            and marker.resolve() == marker and info.st_uid == 0 and info.st_mode & 0o022 == 0,
            f"安装根的现有上级目录 {marker} 须为 root 所有的真实目录，且组和其他账号不可写。")
    will_create = marker != root.parent
    if os.geteuid() != 0:
        return f"{root}（root 特权阶段将创建私有安装根；现有上级目录 {marker} 已核验）"
    require(os.access(marker, os.W_OK | os.X_OK),
            f"root 不能写入安装根的现有上级目录 {marker}。")
    suffix = f"尚不存在，安装时自动补齐 {len(root.parts) - len(marker.parts) - 1} 级父目录" if will_create else "尚不存在"
    return f"{root}（{suffix}，并创建 0700 私有安装根交专用服务账号所有）"


def check_origin(args):
    origin = getattr(args, "origin", None)
    if args.mode == "local":
        require(not origin, "本机模式不可指定 --origin，不会生成外部入口。")
        return "仅本机模式，不配置外部入口"
    scheme = "http" if args.mode == "intranet-http" else "https"
    require(origin, f"{args.mode} 模式须提供管理员批准的 --origin {scheme.upper()} 域名。")
    host = authority(origin, scheme)
    return f"{scheme}://{host}（符合域名与模式规则；获准归属和入口路由仍须管理员确认）"


def check_version(args):
    version = getattr(args, "version", None)
    require(matches(VERSION, version), "版本须为三段数字。")
    return version


def os_release():
    data = {}
    try:
        raw = Path("/etc/os-release").read_text(encoding="utf-8", errors="strict")
    except OSError:
        return data
    require(len(raw) <= 65536, "/etc/os-release 异常。")
    for line in raw.splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if matches(r"[A-Z][A-Z0-9_]{1,63}", key):
            data[key] = value.strip().strip("\"'")
    return data


def package_manager():
    for name, path in (("apt", Path("/usr/bin/apt-get")), ("dnf", Path("/usr/bin/dnf")),
                       ("yum", Path("/usr/bin/yum"))):
        if path.is_file() and os.access(path, os.X_OK):
            return name
    return None


def system_tool(name):
    for folder in (Path("/usr/sbin"), Path("/sbin"), Path("/usr/bin"), Path("/bin")):
        path = folder / name
        if path.is_file() and os.access(path, os.X_OK):
            return path
    return None


def _run_control(argv, label, *, timeout=900, extra_env=None):
    env = dict(ENV)
    if extra_env:
        env.update(extra_env)
    try:
        result = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Blocked(f"{label}无法执行：{type(exc).__name__}。") from None
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip()
        detail = re.sub(r"[\x00-\x1f\x7f]+", " ", detail)[-600:]
        suffix = f"；最后输出：{detail}" if detail else ""
        raise Blocked(f"{label}失败（退出码 {result.returncode}）；系统未完成自动配置{suffix}")
    return result


def _package_env(manager):
    if manager == "apt":
        return {"DEBIAN_FRONTEND": "noninteractive", "APT_LISTCHANGES_FRONTEND": "none"}
    return {"LC_ALL": "C"}


def refresh_distro_packages():
    manager = package_manager()
    require(manager is not None, "未找到 apt-get、dnf 或 yum，不能自动安装缺少的系统依赖。")
    if manager == "apt":
        _run_control(["/usr/bin/apt-get", "-o", "DPkg::Lock::Timeout=120", "update"],
                     "刷新 APT 软件包索引", extra_env=_package_env(manager))
    return manager


def _apt_package_exists(name):
    executable = system_tool("apt-cache")
    if executable is None:
        return False
    try:
        result = subprocess.run([str(executable), "show", name], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=30, env=dict(ENV))
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def install_distro_packages(packages, *, refresh=True):
    packages = list(dict.fromkeys(packages))
    if not packages:
        return "无需安装系统软件包"
    require(os.geteuid() == 0, "安装系统依赖需要特权准备阶段。")
    manager = package_manager()
    require(manager is not None, "未找到 apt-get、dnf 或 yum，不能自动安装缺少的系统依赖。")
    env = _package_env(manager)
    if manager == "apt":
        if refresh:
            _run_control(["/usr/bin/apt-get", "-o", "DPkg::Lock::Timeout=120", "update"],
                         "刷新 APT 软件包索引", extra_env=env)
        _run_control(["/usr/bin/apt-get", "-y", "--no-install-recommends", "install", *packages],
                     f"安装 APT 软件包 {' '.join(packages)}", extra_env=env)
    else:
        executable = "/usr/bin/dnf" if manager == "dnf" else "/usr/bin/yum"
        options = ["--setopt=install_weak_deps=False"] if manager == "dnf" else []
        _run_control([executable, "-y", *options, "install", *packages],
                     f"安装 {manager} 软件包 {' '.join(packages)}", extra_env=env)
    return f"已通过 {manager} 安装：{', '.join(packages)}"


def _python_archive_members(package):
    regulars, links, directories = [], [], []
    seen = set()
    for member in package.getmembers():
        name = member.name
        require(type(name) is str and name and "\x00" not in name and "\\" not in name
                and not name.startswith("/") and posixpath.normpath(name) == name
                and (name == "python" or name.startswith("python/"))
                and ".." not in name.split("/") and name not in seen,
                "固定 Python 归档含有不安全或重复路径。")
        seen.add(name)
        if member.isreg():
            regulars.append(member)
        elif member.isdir():
            directories.append(member)
        elif member.issym():
            target = member.linkname
            require(type(target) is str and target and "\x00" not in target and "\\" not in target
                    and not target.startswith("/"), "固定 Python 归档含有异常链接。")
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
            require(resolved == "python" or resolved.startswith("python/"),
                    "固定 Python 归档的链接越出安装目录。")
            links.append(member)
        else:
            raise Blocked("固定 Python 归档含有设备、硬链接或其他不支持成员。")
    return regulars, directories, links


def _extract_python(archive, work):
    """Extract the pinned relocatable CPython tree without tar ownership, links or path traversal."""
    with tarfile.open(archive, "r:gz") as package:
        regulars, directories, links = _python_archive_members(package)
        root = work / "python"
        root.mkdir(mode=0o755)
        directories_to_chmod = {root}
        for member in directories + regulars + links:
            target = work / member.name
            while target != root:
                target = target.parent
                directories_to_chmod.add(target)
        for member in sorted(directories, key=lambda item: item.name):
            target = work / member.name
            target.mkdir(mode=0o755, parents=True, exist_ok=True)
        for member in sorted(regulars, key=lambda item: item.name):
            target = work / member.name
            target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            source = package.extractfile(member)
            require(source is not None, "固定 Python 归档成员不可读取。")
            mode = 0o755 if member.mode & 0o111 else 0o644
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
            with os.fdopen(fd, "wb") as output, source:
                os.fchown(output.fileno(), 0, 0)
                os.fchmod(output.fileno(), mode)
                while True:
                    chunk = source.read(MIB)
                    if not chunk:
                        break
                    output.write(chunk)
        for member in sorted(links, key=lambda item: item.name):
            target = work / member.name
            target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            os.symlink(member.linkname, target)
            os.chown(target, 0, 0, follow_symlinks=False)
    for directory in sorted(directories_to_chmod, key=str):
        directory.chmod(0o755)
    os.chown(root, 0, 0)
    return root


def installed_python():
    if not PYTHON_HOME.exists() and not PYTHON_HOME.is_symlink():
        return None
    require(PYTHON_BIN.is_file() and not PYTHON_BIN.is_symlink(),
            f"{PYTHON_HOME} 已存在但不是完整的受保护 Python {PYTHON_VERSION}；不会覆盖疑似现有安装。")
    return approved_python(PYTHON_BIN, path_sha256(PYTHON_BIN))


def provision_python():
    require(os.geteuid() == 0, "安装固定 Python 3.12 需要 root 特权准备阶段。")
    found = installed_python()
    if found:
        return found
    require(not PYTHON_HOME.exists() and not PYTHON_HOME.is_symlink(),
            f"{PYTHON_HOME} 已被占用；不会覆盖。")
    secure_mkdirs(PYTHON_HOME.parent)
    with tempfile.TemporaryDirectory(prefix=".pivot-python-", dir=str(PYTHON_HOME.parent)) as folder:
        work = Path(folder)
        archive = work / "python.tar.gz"
        with _github_download(PYTHON_URL) as stream:
            write_verified(stream, archive, PYTHON_ARCHIVE_SIZE, PYTHON_ARCHIVE_SHA)
        extracted = _extract_python(archive, work)
        require(not PYTHON_HOME.exists() and not PYTHON_HOME.is_symlink(),
                f"{PYTHON_HOME} 在安装期间被其他进程占用；不会覆盖。")
        os.rename(extracted, PYTHON_HOME)
    try:
        result = approved_python(PYTHON_BIN, path_sha256(PYTHON_BIN))
    except BaseException:
        failed = PYTHON_HOME.with_name(PYTHON_HOME.name + ".invalid-" + os.urandom(6).hex())
        try:
            os.rename(PYTHON_HOME, failed)
        except OSError:
            pass
        raise
    return result


def ensure_python(args, *, provisioning):
    explicit = getattr(args, "python", None)
    explicit_pin = getattr(args, "python_sha256", None)
    if explicit is not None or explicit_pin is not None:
        return approved_python(explicit, explicit_pin)
    found = installed_python()
    if found:
        args.python = Path(found["source"])
        args.python_sha256 = found["base"]["sha256"]
        return found
    if not provisioning:
        raise Planned(
            f"将自动下载固定 Python {PYTHON_VERSION}（{PYTHON_RELEASE} 构建），校验 "
            f"{PYTHON_ARCHIVE_SIZE} 字节与 SHA-256，并安装到 {PYTHON_HOME}")
    found = provision_python()
    args.python = Path(found["source"])
    args.python_sha256 = found["base"]["sha256"]
    return found


def ca_store_available():
    paths = ssl.get_default_verify_paths()
    return bool((paths.cafile and Path(paths.cafile).is_file())
                or (paths.capath and Path(paths.capath).is_dir()))


def ensure_ca_store(*, provisioning):
    if ca_store_available():
        return "系统 CA 信任库可用"
    manager = package_manager()
    if not provisioning:
        require(manager is not None,
                "系统缺少 CA 信任库，且当前为只读预检；请用正式安装自动补齐或安装 ca-certificates。")
        raise Blocked("系统缺少 CA 信任库；正式安装会通过软件包管理器自动安装 ca-certificates。")
    require(manager is not None, "系统缺少 CA 信任库，且没有 apt-get、dnf 或 yum。")
    return install_distro_packages(["ca-certificates"])


def ensure_support_packages(*, openssl_required, update_manager=False):
    manager = package_manager()
    missing = []
    if manager == "apt":
        names = {"certificates": "ca-certificates", "openssl": "openssl",
                 "accounts": "passwd", "systemd": "systemd"}
    elif manager in ("dnf", "yum"):
        names = {"certificates": "ca-certificates", "openssl": "openssl",
                 "accounts": "shadow-utils", "systemd": "systemd"}
    else:
        names = {}
    if not ca_store_available():
        missing.append("certificates")
    if openssl_required and system_tool("openssl") is None:
        missing.append("openssl")
    if not all(system_tool(name) is not None for name in ("useradd", "groupadd", "usermod")):
        missing.append("accounts")
    if system_tool("systemctl") is None:
        missing.append("systemd")
    update_missing = (
        (not Path("/run/dbus/system_bus_socket").is_socket(), _polkit_daemon() is None)
        if update_manager else (False, False)
    )
    if missing or any(update_missing):
        gaps = []
        if "certificates" in missing:
            gaps.append("CA 信任库")
        if "openssl" in missing:
            gaps.append("OpenSSL")
        if "accounts" in missing:
            gaps.append("专用账号工具")
        if "systemd" in missing:
            gaps.append("systemd 命令")
        if update_missing[0]:
            gaps.append("D-Bus")
        if update_missing[1]:
            gaps.append("Polkit")
        require(manager is not None,
                f"系统缺少 {'、'.join(gaps)}，且没有 apt-get、dnf 或 yum 可自动补齐。")
    refreshed = False
    if manager == "apt" and update_missing[1]:
        refresh_distro_packages()
        refreshed = True
    packages = [names[key] for key in missing if key in names]
    if update_missing[0]:
        packages.append("dbus")
    if update_missing[1]:
        if manager == "apt":
            if _apt_package_exists("polkitd"):
                packages.append("polkitd")
            elif _apt_package_exists("policykit-1"):
                packages.append("policykit-1")
            else:
                raise Blocked("APT 软件源中没有可安装的 Polkit（polkitd 或 policykit-1）。")
        else:
            packages.append("polkit")
    if packages:
        install_distro_packages(packages, refresh=(manager == "apt" and not refreshed))
    if any(update_missing):
        ensure_update_manager_services()
    return "CA 信任库、账号工具与 systemd 命令已就绪"


def _group_or_none(name):
    try:
        return grp.getgrnam(name)
    except KeyError:
        return None


def _user_or_none(name):
    try:
        return pwd.getpwnam(name)
    except KeyError:
        return None


def _nonlogin_shell(account):
    return Path(account.pw_shell).name in ("nologin", "false")


def ensure_group(name):
    existing = _group_or_none(name)
    if existing:
        require(existing.gr_gid != 0, f"系统组 {name} 的 GID 为 0，拒绝复用。")
        return existing
    require(os.geteuid() == 0, "创建专用系统组需要 root 特权准备阶段。")
    groupadd = system_tool("groupadd")
    require(groupadd is not None, "缺少 groupadd，无法创建专用系统组。")
    _run_control([str(groupadd), "--system", name], f"创建服务组 {name}")
    created = _group_or_none(name)
    require(created is not None and created.gr_gid != 0, f"创建系统组 {name} 后未找到非 root 组。")
    return created


def ensure_user(name, group, *, uid=None):
    matching_group = _group_or_none(group)
    require(matching_group is not None and matching_group.gr_gid != 0,
            f"专用账号 {name} 的同名主组 {group} 尚未准备。")
    existing = _user_or_none(name)
    if existing:
        require(existing.pw_uid != 0 and existing.pw_gid != 0, f"{name} 不是允许的服务账号。")
        require(uid is None or existing.pw_uid == uid,
                f"现有账号 {name} 的 UID 为 {existing.pw_uid}，与批准的 {uid} 不一致。")
        require(_nonlogin_shell(existing),
                f"现有账号 {name} 使用可登录 shell（{existing.pw_shell}），拒绝作为专用服务账号。")
        require(existing.pw_gid == matching_group.gr_gid,
                f"现有账号 {name} 的主组不是专用组 {group}，拒绝复用或改写其主组。")
        return existing
    if uid is not None:
        require(type(uid) is int and 1 <= uid <= 2**31 - 1, "账号 UID 无效。")
        try:
            occupied = pwd.getpwuid(uid)
        except KeyError:
            occupied = None
        require(occupied is None or occupied.pw_name == name,
                f"UID {uid} 已被账号 {occupied.pw_name if occupied else ''} 使用。")
    require(os.geteuid() == 0, "创建专用服务账号需要 root 特权准备阶段。")
    useradd = system_tool("useradd")
    require(useradd is not None, "缺少 useradd，无法创建专用服务账号。")
    shell = system_tool("nologin")
    if shell is None:
        shell = system_tool("false")
    require(shell is not None, "缺少 nologin 或 false，无法建立不可登录的服务账号。")
    argv = [str(useradd), "--system", "--gid", str(group), "--home-dir", "/nonexistent",
            "--no-create-home", "--shell", str(shell)]
    if uid is not None:
        argv += ["--uid", str(uid)]
    argv.append(name)
    _run_control(argv, f"创建专用账号 {name}")
    created = _user_or_none(name)
    require(created is not None and created.pw_uid != 0, f"创建账号 {name} 后未找到非 root 身份。")
    return created


def _validate_service_identity(name, group_name, requested_uid=None):
    """Validate an existing dedicated identity without planning or applying repairs."""
    group = _group_or_none(group_name)
    user = _user_or_none(name)
    if group is not None and group.gr_gid == 0:
        raise Blocked(f"系统组 {group_name} 的 GID 为 0，拒绝复用。")
    if group is not None:
        owners = sorted(item.gr_name for item in grp.getgrall() if item.gr_gid == group.gr_gid)
        require(owners == [group.gr_name],
                f"系统组 {group_name} 的 GID {group.gr_gid} 与已有组共用，无法作为独立隔离组。")
    if user is not None and (user.pw_uid == 0 or user.pw_gid == 0):
        raise Blocked(f"现有账号 {name} 不是独立非 root 服务身份，拒绝复用。")
    if user is not None:
        require(_nonlogin_shell(user),
                f"现有账号 {name} 使用可登录 shell（{user.pw_shell}），拒绝作为专用服务账号。")
        require(group is not None,
                f"现有账号 {name} 的主组 {group_name} 不存在，拒绝猜测或改绑已有账号。")
        require(user.pw_gid == group.gr_gid,
                f"现有 {name} 账号/组不是独立非 root 服务身份，拒绝复用。")
        require(requested_uid is None or user.pw_uid == requested_uid,
                f"现有账号 {name} 的 UID 为 {user.pw_uid}，与指定值 {requested_uid} 不一致。")
        owners = sorted(item.pw_name for item in pwd.getpwall() if item.pw_uid == user.pw_uid)
        require(owners == [name],
                f"UID {user.pw_uid} 与其他现有账号共用，无法保证 {name} 的独立身份。")
    elif requested_uid is not None:
        require(type(requested_uid) is int and 1 <= requested_uid <= 2**31 - 1,
                "入口账号 UID 必须是非零整数。")
        owners = sorted(item.pw_name for item in pwd.getpwall() if item.pw_uid == requested_uid)
        require(not owners, f"UID {requested_uid} 已属于账号 {', '.join(owners)}，不会接管或共用。")
    return group, user


def _ensure_service_group_member(account, group):
    try:
        groups = os.getgrouplist(account.pw_name, account.pw_gid)
    except OSError:
        groups = []
    if group.gr_gid in groups:
        return
    usermod = system_tool("usermod")
    require(usermod is not None, f"缺少 usermod，无法把 {account.pw_name} 加入服务组 {group.gr_name}。")
    _run_control([str(usermod), "-a", "-G", group.gr_name, account.pw_name],
                 f"将账号 {account.pw_name} 加入服务组 {group.gr_name}")
    groups = os.getgrouplist(account.pw_name, account.pw_gid)
    require(group.gr_gid in groups,
            f"账号 {account.pw_name} 无法加入服务组 {group.gr_name}。")


def prepare_service_accounts(args):
    require(os.geteuid() == 0, "系统账号准备需要 root 特权准备阶段。")
    names = [SERVICE_ACCOUNT]
    if args.mode == "intranet-http":
        names.append(INGRESS_ACCOUNT)
    if uses_update_slot(args):
        names.append(UPDATER_ACCOUNT)
    _require_distinct_identities(names)
    _validate_service_identity(SERVICE_ACCOUNT, SERVICE_ACCOUNT)
    if args.mode == "intranet-http":
        _validate_service_identity(
            INGRESS_ACCOUNT, INGRESS_ACCOUNT, getattr(args, "ingress_uid", None))
    if uses_update_slot(args):
        _validate_service_identity(UPDATER_ACCOUNT, UPDATER_ACCOUNT)
    service_group = ensure_group(SERVICE_ACCOUNT)
    service = ensure_user(SERVICE_ACCOUNT, SERVICE_ACCOUNT)
    require(service.pw_gid == service_group.gr_gid,
            f"现有账号 {SERVICE_ACCOUNT} 的主组不是专用组 {SERVICE_ACCOUNT}，拒绝接管。")
    ingress = None
    if args.mode == "intranet-http":
        ingress_group = ensure_group(INGRESS_ACCOUNT)
        ingress = ensure_user(INGRESS_ACCOUNT, INGRESS_ACCOUNT, uid=getattr(args, "ingress_uid", None))
        require(ingress.pw_gid == ingress_group.gr_gid,
                f"现有账号 {INGRESS_ACCOUNT} 的主组不是专用组 {INGRESS_ACCOUNT}，拒绝接管。")
        _ensure_service_group_member(ingress, service_group)
        args.ingress_uid = ingress.pw_uid
    updater = None
    if uses_update_slot(args):
        ensure_group(UPDATER_ACCOUNT)
        updater = ensure_user(UPDATER_ACCOUNT, UPDATER_ACCOUNT)
        require(updater.pw_gid == _group_or_none(UPDATER_ACCOUNT).gr_gid,
                f"现有账号 {UPDATER_ACCOUNT} 的主组不是专用组 {UPDATER_ACCOUNT}，拒绝接管。")
        _ensure_service_group_member(updater, service_group)
    identities = [service] + ([ingress] if ingress else []) + ([updater] if updater else [])
    require(len({item.pw_uid for item in identities}) == len(identities),
            "服务、入口和更新控制器必须使用三个独立的非 root UID。")
    return service, ingress, updater


def _require_distinct_identities(names):
    seen = {}
    for name in names:
        user = _user_or_none(name)
        if user is None:
            continue
        if user.pw_uid in seen:
            raise Blocked(f"账号 {name} 与 {seen[user.pw_uid]} 共用 UID {user.pw_uid}，拒绝复用。")
        seen[user.pw_uid] = name


def prepare_install_root(args, uid, gid):
    require(os.geteuid() == 0, "创建受保护安装根需要 root 特权准备阶段。")
    root = args.root
    require(root is not None and root.is_absolute() and str(root) != "/"
            and matches(r"/[A-Za-z0-9_./-]+", str(root)),
            "安装路径须为绝对路径，只允许字母、数字、点、短线、下划线和斜线。")
    physical(root)
    require(not root.exists() and not root.is_symlink(), "目标目录已存在，不会覆盖或重装。")
    marker = root.parent
    missing = []
    while True:
        try:
            marker.lstat()
            break
        except FileNotFoundError:
            missing.append(marker)
            marker = marker.parent
    info = marker.lstat()
    require(stat.S_ISDIR(info.st_mode) and not stat.S_ISLNK(info.st_mode)
            and marker.resolve() == marker and info.st_uid == 0
            and info.st_mode & 0o022 == 0,
            f"安装根的现有上级目录 {marker} 不可信或可被其他账号写入。")
    for directory in reversed(missing):
        directory.mkdir(mode=0o755)
        directory.chmod(0o755)
        os.chown(directory, 0, 0)
    root.mkdir(mode=0o700)
    os.chown(root, uid, gid)
    root.chmod(0o700)
    args._prepared_root = True
    return root


def ensure_bootstrap_guard():
    require(os.geteuid() == 0, "安装受保护启动器需要 root 特权准备阶段。")
    data = Path(__file__).read_bytes()
    return install_admin_bytes(INSTALLER_GUARD, data, sha(data), mode=0o755)


def chown_tree(path, uid, gid):
    def visit(item):
        info = item.lstat()
        require(not stat.S_ISLNK(info.st_mode), f"暂存目录含有链接：{item}")
        os.chown(item, uid, gid, follow_symlinks=False)
        if stat.S_ISDIR(info.st_mode):
            for child in sorted(item.iterdir()):
                visit(child)

    visit(path)
    path.chmod(0o700)


def drop_privileges(uid, gid, groups=()):
    require(os.geteuid() == 0 and type(uid) is int and uid > 0
            and type(gid) is int and gid > 0, "特权降级参数无效。")
    groups = tuple(groups)
    require(all(type(item) is int and item > 0 for item in groups), "附加服务组参数无效。")
    os.setgroups(list(dict.fromkeys(groups)))
    os.setgid(gid)
    os.setuid(uid)
    require(os.geteuid() == uid and os.getegid() == gid, "未能切换到专用非 root 服务账号。")


def run_as_user(argv, uid, gid, label, *, cwd=None, env=None, data=b"", timeout=180, groups=()):
    require(os.geteuid() == 0 and type(uid) is int and 0 < uid < 2**31
            and type(gid) is int and 0 < gid < 2**31, "受限子进程身份无效。")
    require(all(isinstance(item, (str, Path)) for item in argv), "受限子进程命令无效。")
    try:
        process = subprocess.Popen(
            [str(item) for item in argv], cwd=cwd, env=dict(ENV, **(env or {})),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            preexec_fn=lambda: drop_privileges(uid, gid, groups))
        stdout, stderr = process.communicate(data, timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise Blocked(f"{label}超时；已终止该子进程。") from None
    except (OSError, subprocess.SubprocessError) as exc:
        raise Blocked(f"{label}无法执行：{type(exc).__name__}。") from None
    if process.returncode != 0:
        detail = stderr.decode("utf-8", "replace").strip()
        detail = re.sub(r"[\x00-\x1f\x7f]+", " ", detail)[-400:]
        suffix = f"；最后输出：{detail}" if detail else ""
        raise Blocked(f"{label}失败（退出码 {process.returncode}）{suffix}")
    return stdout


BUN_CACHE = "state/home/.config/magpie/runtimes/bun/install-cache"


def service_unit(base, uid, gid, pin, *, guard_python=PYTHON_BIN, managed=None, isolate_cache=False):
    base = physical(base)
    require(matches(SHA, pin),
            "服务运行时绑定无效。")
    require(type(uid) is int and 0 < uid < 2**31 and type(gid) is int and 0 < gid < 2**31,
            "服务账号 UID/GID 无效。")
    require(re.fullmatch(r"/[A-Za-z0-9_./-]+", str(base)) and ".." not in base.parts,
            "安装路径含不安全字符。")
    guard_python = physical(Path(guard_python))
    require(re.fullmatch(r"/[A-Za-z0-9_./-]+", str(guard_python)) and ".." not in guard_python.parts,
            "启动保护解释器路径含不安全字符。")
    run = f"{guard_python} -I -B -S {INSTALLER_GUARD} --service {base} {pin}"
    extra = ""
    if managed is not None:
        profile, expected = managed
        require(re.fullmatch(r"/[A-Za-z0-9_./-]+", str(profile)) and ".." not in Path(profile).parts
                and matches(SHA, expected), "更新控制配置路径或摘要无效。")
        extra = f" --web-update {profile} {expected}"
    # Bun hardlinks plugin files to its cache when both live on the same filesystem.
    cache = (f"TemporaryFileSystem={base}/{BUN_CACHE}:rw,nosuid,nodev,mode=0700,uid={uid},gid={gid}\n"
             if isolate_cache else "")
    return f"""[Unit]
Description=Pivot V1 private workspace
After=network.target
StartLimitIntervalSec=180
StartLimitBurst=3

[Service]
Type=exec
User={uid}
Group={gid}
WorkingDirectory={base}/app
RuntimeDirectory=pivot2-v1
RuntimeDirectoryMode=0750
UMask=0077
ExecStart={run} start{extra}
ExecStartPost={run} ready{extra}
Restart=on-failure
RestartSec=5
TimeoutStartSec=150
TimeoutStopSec=75
KillMode=mixed
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ReadWritePaths={base}/state
{cache}
[Install]
WantedBy=multi-user.target
"""


def install_system_service(base, uid, gid, pin, *, guard_python=PYTHON_BIN, managed=None):
    require(os.geteuid() == 0, "登记系统服务需要 root 特权准备阶段。")
    check_service_registration()
    content = service_unit(base, uid, gid, pin, guard_python=guard_python, managed=managed).encode()
    systemctl = system_tool("systemctl")
    require(systemctl is not None, "缺少 systemctl，不能登记和启动系统服务。")
    created = False
    try:
        fd = os.open(SYSTEM_UNIT, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        created = True
        try:
            os.fchown(fd, 0, 0)
            os.fchmod(fd, 0o644)
            view = memoryview(content)
            while view:
                written = os.write(fd, view)
                require(written > 0, "写入 systemd 单元失败。")
                view = view[written:]
            os.fsync(fd)
        finally:
            os.close(fd)
        analyzer = system_tool("systemd-analyze")
        if analyzer is not None:
            _run_control([str(analyzer), "verify", str(SYSTEM_UNIT)], "校验 systemd 单元", timeout=45)
        _run_control([str(systemctl), "daemon-reload"], "重新加载 systemd 配置", timeout=45)
        _run_control([str(systemctl), "enable", "--now", "pivot2-v1.service"],
                     "启用并启动 Pivot 服务", timeout=190)
        _run_control([str(systemctl), "is-active", "--quiet", "pivot2-v1.service"],
                     "确认 Pivot 服务状态", timeout=30)
        state = Path(base) / "state"
        info = state.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == uid and info.st_gid == gid
                and stat.S_IMODE(info.st_mode) == 0o700,
                "首次实例状态目录的归属或权限不正确。")
        instance = state / "instance"
        record = instance.lstat()
        require(stat.S_ISREG(record.st_mode) and record.st_nlink == 1
                and record.st_uid == uid and record.st_gid == gid
                and not record.st_mode & 0o077 and 0 < record.st_size <= 1024,
                "服务未完成首次实例初始化。")
        require(not (state / "first-start").exists(), "首次数据库和实例初始化未完成。")
    except BaseException:
        if created:
            for argv in ([str(systemctl), "disable", "--now", "pivot2-v1.service"],
                         [str(systemctl), "daemon-reload"]):
                try:
                    subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=45, env=dict(ENV))
                except (OSError, subprocess.SubprocessError):
                    pass
            try:
                current = SYSTEM_UNIT.lstat()
                if (stat.S_ISREG(current.st_mode) and current.st_nlink == 1
                        and SYSTEM_UNIT.read_bytes() == content):
                    SYSTEM_UNIT.unlink()
                    subprocess.run([str(systemctl), "daemon-reload"], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=45, env=dict(ENV))
            except (OSError, subprocess.SubprocessError):
                pass
        raise
    return SYSTEM_UNIT


def install_updater_code(source):
    """Install an independent root-owned controller tree from the verified snapshot."""
    require(os.geteuid() == 0, "准备受控更新控制器需要 root 特权准备阶段。")
    source = physical(Path(source))
    require(source.is_dir() and not source.is_symlink(), "受审源码目录不可用。")
    require(not UPDATER_CODE.parent.exists() and not UPDATER_CODE.parent.is_symlink(),
            f"更新控制器目录 {UPDATER_CODE.parent} 已存在，拒绝接管。")
    secure_mkdirs(UPDATER_CODE.parent, mode=0o755)
    UPDATER_CODE.mkdir(mode=0o755)
    os.chown(UPDATER_CODE, 0, 0)
    UPDATER_CODE.chmod(0o755)
    for name in ("deploy", "pivot_release_update", "pivot_cloud"):
        _copy_plain_tree(source / name, UPDATER_CODE / name)
    install_root = UPDATER_CODE / "install"
    install_root.mkdir(mode=0o755)
    os.chown(install_root, 0, 0)
    install_root.chmod(0o755)
    bootstrap = Path(__file__).read_bytes()
    install_owned_bytes(install_root / "pivot.py", bootstrap, 0, 0, 0o644)
    verify_root_tree(UPDATER_CODE)
    return UPDATER_CODE


def provision_updater_runtime(python, wheelhouse):
    """Create a separate root-owned dependency runtime for the update controller."""
    require(os.geteuid() == 0, "准备受控更新运行时需要 root 特权准备阶段。")
    require(not UPDATER_RUNTIME.exists() and not UPDATER_RUNTIME.is_symlink(),
            f"更新控制器运行时 {UPDATER_RUNTIME} 已存在，拒绝接管。")
    UPDATER_RUNTIME.mkdir(mode=0o755)
    os.chown(UPDATER_RUNTIME, 0, 0)
    UPDATER_RUNTIME.chmod(0o755)
    source = physical(Path(python["source"]))
    with install_workdir() as home:
        env = dict(ENV, HOME=str(home), PIP_CONFIG_FILE=os.devnull,
                   XDG_CACHE_HOME=str(home / "cache"), PYTHONDONTWRITEBYTECODE="1")
        with regular(source, admin=True) as (fd, _):
            made = invoke(fd, source, ["-m", "venv", "--copies", str(UPDATER_RUNTIME)],
                          env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
        require(made.returncode == 0, "创建受控更新控制器独立运行时失败。")
        runtime_python = UPDATER_RUNTIME / "bin/python"
        with regular(runtime_python, admin=True) as (fd, _):
            installed = invoke(
                fd, runtime_python,
                ["-m", "pip", "--isolated", "install", "--disable-pip-version-check",
                 "--no-cache-dir", "--no-index", "--no-compile", "--only-binary=:all:",
                 "--require-hashes", "--find-links", str(wheelhouse),
                 "-r", str(Path(wheelhouse) / "requirements.txt")],
                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
        require(installed.returncode == 0, "受控更新控制器离线依赖安装失败。")
    _normalize_runtime_permissions(UPDATER_RUNTIME)
    verify_root_tree(UPDATER_RUNTIME, allowed_roots=(Path(python["source"]).parent.parent,))
    return UPDATER_RUNTIME


def _normalize_runtime_permissions(root):
    """Normalize a root-owned runtime tree without following symlinks or changing owners."""
    root = physical(Path(root))
    require(stat.S_ISDIR(root.lstat().st_mode), f"待规范运行时不是真实目录：{root}")
    pending = [root]
    while pending:
        current = pending.pop()
        current.chmod(0o755)
        for item in current.iterdir():
            info = item.lstat()
            if stat.S_ISDIR(info.st_mode):
                pending.append(item)
            elif stat.S_ISREG(info.st_mode):
                item.chmod(0o755 if info.st_mode & stat.S_IXUSR else 0o644)


def _polkit_daemon():
    for path in (Path("/usr/lib/polkit-1/polkitd"), Path("/usr/libexec/polkitd")):
        if path.is_file():
            return path
    return None


def ensure_update_manager_services():
    """Start the installed D-Bus and Polkit services without replacing other units."""
    require(os.geteuid() == 0, "启动 D-Bus 与 Polkit 需要 root 特权准备阶段。")
    systemctl = system_tool("systemctl")
    require(systemctl is not None, "缺少 systemctl，不能启用受控更新权限。")
    if not Path("/run/dbus/system_bus_socket").is_socket():
        _run_control([str(systemctl), "start", "dbus.service"], "启动 D-Bus", timeout=60)
    _run_control([str(systemctl), "start", "polkit.service"], "启动 Polkit", timeout=60)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if Path("/run/dbus/system_bus_socket").is_socket() and _polkit_daemon() is not None:
            return "D-Bus 与 Polkit 已运行"
        time.sleep(0.25)
    raise Blocked("D-Bus 或 Polkit 启动后仍不可用；未安装受控更新槽。")


def updater_unit(profile, profile_sha256):
    require(os.geteuid() == 0, "生成更新控制器单元需要 root 特权准备阶段。")
    updater = _user_or_none(UPDATER_ACCOUNT)
    require(updater is not None and updater.pw_uid > 0 and updater.pw_gid > 0,
            "更新控制器专用账号尚未创建。")
    require(matches(SHA, profile_sha256), "更新控制器配置摘要无效。")
    profile = physical(Path(profile))
    require(re.fullmatch(r"/[A-Za-z0-9_./-]+", str(profile)) and ".." not in profile.parts,
            "更新控制器配置路径无效。")
    command = (
        f"{UPDATER_RUNTIME / 'bin/python'} -I -B "
        f"{UPDATER_CODE / 'deploy/release_service.py'} "
        f"--profile {profile} --profile-sha256 {profile_sha256}"
    )
    credential = f"LoadCredential=pivot-github:{GITHUB_READ_TOKEN}\n" if GITHUB_READ_TOKEN.exists() else ""
    return f"""[Unit]
Description=Pivot V1 controlled release updater
After=network-online.target pivot2-v1.service
Wants=network-online.target
StartLimitIntervalSec=180
StartLimitBurst=3

[Service]
Type=exec
User={updater.pw_uid}
Group={updater.pw_gid}
SupplementaryGroups={SERVICE_ACCOUNT}
WorkingDirectory={UPDATER_CODE}
UMask=0077
Environment=PYTHONDONTWRITEBYTECODE=1
{credential}ExecStart={command}
Restart=on-failure
RestartSec=5
TimeoutStartSec=45
TimeoutStopSec=75
KillMode=mixed
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths={UPDATER_ROOT}

[Install]
WantedBy=multi-user.target
"""


def updater_polkit_rule():
    # Polkit exposes the resolved Unix account as subject.user, not a numeric uid.
    return f"""polkit.addRule(function(action, subject) {{
    if (action.id !== "org.freedesktop.systemd1.manage-units") {{
        return polkit.Result.NOT_HANDLED;
    }}
    var unit = action.lookup("unit");
    var verb = action.lookup("verb");
    if (subject.user === "{UPDATER_ACCOUNT}" && unit === "pivot2-v1.service" &&
        (verb === "start" || verb === "stop")) {{
        return polkit.Result.YES;
    }}
    return polkit.Result.NOT_HANDLED;
}});
"""


DATABASE_PROVISION = r"""
import json
import re
import sys
from pathlib import Path

import psycopg
from psycopg import sql


base = Path(sys.argv[1])
port = int(sys.argv[2])
action = sys.argv[3]
runtime = base / "runtime"
if not (sys.platform == "linux" and sys.executable == str(runtime / "bin/python")
        and sys.prefix == str(runtime) and 1 <= port <= 65535):
    raise SystemExit("database helper runtime is not the selected instance")
try:
    payload = json.load(sys.stdin)
except Exception:
    raise SystemExit("database helper input is invalid")
if not isinstance(payload, dict):
    raise SystemExit("database helper input is invalid")
key_path = base / "state" / "postgres.key"
key = key_path.read_text(encoding="ascii").strip()
if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", key):
    raise SystemExit("instance database credential is malformed")
admin_dsn = f"postgresql://pivot:{key}@127.0.0.1:{port}/postgres"
try:
    with psycopg.connect(admin_dsn, connect_timeout=5) as db:
        db.execute("SET LOCAL statement_timeout = '5000ms'")
        data_directory = db.execute("SHOW data_directory").fetchone()[0]
        schema = db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        if Path(data_directory) != base / "state" / "postgres" or schema != "0005":
            raise SystemExit("instance database identity or schema mismatch")
        if action == "inspect":
            result = {"schema": schema, "data_directory": data_directory}
        elif action == "reader":
            role = payload.get("role")
            password = payload.get("password")
            if (role != "pivot2_updater"
                    or not isinstance(password, str)
                    or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", password)):
                raise SystemExit("database reader request is invalid")
            if db.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
                raise SystemExit("database reader role already exists")
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(role), sql.Literal(password)))
            db.execute(sql.SQL("GRANT CONNECT ON DATABASE postgres TO {}").format(sql.Identifier(role)))
            db.execute(sql.SQL("GRANT pg_read_all_settings TO {}").format(sql.Identifier(role)))
            db.execute(sql.SQL("GRANT pg_read_all_data TO {}").format(sql.Identifier(role)))
            flags = db.execute(
                "SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls FROM pg_roles WHERE rolname=%s",
                (role,)).fetchone()
            memberships = [db.execute("SELECT pg_has_role(%s, %s, 'MEMBER')",
                                      (role, builtin)).fetchone()[0]
                           for builtin in ("pg_read_all_settings", "pg_read_all_data")]
            if flags != (False, False, False, False) or memberships != [True, True]:
                raise SystemExit("database reader role permissions are not minimal")
            result = {"schema": schema, "data_directory": data_directory, "role": role}
        else:
            raise SystemExit("unknown database helper action")
except (psycopg.Error, OSError, ValueError, TypeError):
    raise SystemExit("instance database operation failed")
print(json.dumps(result, sort_keys=True, separators=(",", ":")))
"""


def provision_instance_database(args, base, service, *, create_reader=False):
    """Inspect the fresh instance database and optionally create its restricted reader."""
    password = secrets.token_urlsafe(32) if create_reader else None
    payload = {} if not create_reader else {"role": UPDATER_DB_ROLE, "password": password}
    runtime_python = physical(base) / "runtime/bin/python"
    output = run_as_user(
        [runtime_python, "-I", "-B", "-c", DATABASE_PROVISION, str(base),
         str(args.port + 1), "reader" if create_reader else "inspect"],
        service.pw_uid, service.pw_gid,
        "准备更新控制器只读数据库账号" if create_reader else "核对首次数据库版本",
        cwd=base, env={"HOME": str(base / "state/home")},
        data=json.dumps(payload, separators=(",", ":")).encode("ascii"), timeout=60)
    try:
        result = json.loads(output)
    except (UnicodeError, ValueError):
        raise Blocked("数据库核对结果无效；未建立受控更新槽。") from None
    require(type(result) is dict and result.get("schema") == "0005"
            and result.get("data_directory") == str(physical(base) / "state/postgres")
            and (not create_reader or result.get("role") == UPDATER_DB_ROLE),
            "首次数据库版本或数据目录不符合受控更新要求。")
    return password, result


def prepare_update_directories(service_group, updater):
    require(os.geteuid() == 0, "创建受控更新目录需要 root 特权准备阶段。")
    create_protected_dir(UPDATE_CONFIG, 0, 0, 0o755)
    create_protected_dir(UPDATE_RECEIPT, 0, updater.pw_gid, 0o750)
    create_protected_dir(UPDATER_PRIVATE, updater.pw_uid, updater.pw_gid, 0o700)
    create_protected_dir(UPDATER_ROOT, updater.pw_uid, service_group.gr_gid, 0o710)


def _updater_environment(updater):
    return {"HOME": str(UPDATER_PRIVATE), "TMPDIR": str(UPDATER_PRIVATE),
            "PYTHONDONTWRITEBYTECODE": "1"}


def prepare_update_profile(args, host, updater, service_group):
    """Run the signed offline profile preparer as the independent controller identity."""
    script = UPDATER_CODE / "deploy/prepare_github_update_profile.py"
    require(script.is_file() and not script.is_symlink(), "更新控制器配置工具缺失。")
    with tempfile.TemporaryDirectory(prefix=".profile-", dir=UPDATER_PRIVATE) as folder:
        work = Path(folder)
        os.chown(work, updater.pw_uid, updater.pw_gid)
        work.chmod(0o700)
        host_raw = json.dumps(host, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
        host_path = work / "host.json"
        install_owned_bytes(host_path, host_raw, updater.pw_uid, updater.pw_gid, 0o600)
        draft = work / "profile.json"
        output = run_as_user(
            [UPDATER_PYTHON, "-I", "-B", script, "--host", host_path, "--github-immutable",
             "--gh", args.gh, "--gh-sha256", args.gh_sha256,
             "--trusted-root", args.trusted_root, "--trusted-root-sha256", args.trusted_root_sha256,
             "--output", draft],
            updater.pw_uid, updater.pw_gid, "生成受控更新控制器配置",
            cwd=UPDATER_CODE, env=_updater_environment(updater),
            timeout=120, groups=(service_group.gr_gid,))
        reported = output.decode("ascii", "strict").strip()
        require(matches(SHA, reported), "更新控制器配置工具未返回精确摘要。")
        raw = read_owned_bytes(draft, updater.pw_uid, updater.pw_gid, 8192, {0o600})
        require(sha(raw) == reported, "更新控制器配置摘要与生成内容不一致。")
        decoded = json.loads(raw, object_pairs_hook=_object)
        require(type(decoded) is dict and decoded.get("v") == 3
                and decoded.get("source") == NATIVE
                and all(decoded.get(key) == value for key, value in host.items())
                and decoded.get("gh") == str(args.gh)
                and decoded.get("gh_sha256") == args.gh_sha256
                and decoded.get("trusted_root") == str(args.trusted_root)
                and decoded.get("trusted_root_sha256") == args.trusted_root_sha256,
                "更新控制器配置没有精确绑定本机身份和验证器。")
        return raw, reported


def write_update_receipt(base, service, updater, pin, evidence, profile_sha256, worker_protocol):
    """Copy only first-install evidence into a root-owned receipt controlled by installer."""
    require(os.geteuid() == 0, "登记更新证据需要 root 特权准备阶段。")
    base = physical(base)
    for name, expected in evidence.items():
        actual = read_owned_bytes(base / name, service.pw_uid, service.pw_gid,
                                  max(len(expected), 1), {0o600})
        require(actual == expected, f"首装文件 {name} 在准备期间发生变化。")
    installation_raw = read_owned_bytes(base / "installation.json", service.pw_uid, service.pw_gid,
                                        65536, {0o600})
    seal_raw = read_owned_bytes(base / "runtime.seal", service.pw_uid, service.pw_gid,
                                65536, {0o600})
    require(sha(seal_raw) == pin, "首装运行时绑定已改变。")
    instance_raw = read_owned_bytes(base / "state/instance", service.pw_uid, service.pw_gid,
                                    1024, {0o600}).strip()
    try:
        instance = instance_raw.decode("ascii")
    except UnicodeError:
        raise Blocked("首次实例标识不是 ASCII。") from None
    require(matches(r"[0-9a-f]{32}", instance), "首次实例标识无效。")
    manifest_sha256 = sha(evidence["manifest.json"])
    approval = {
        "v": 1,
        "instance": instance,
        "schema": "0005",
        "worker_protocol": worker_protocol,
        "profile_sha256": profile_sha256,
        "manifest_sha256": manifest_sha256,
        "runtime_sha256": pin,
    }
    approval_raw = json.dumps(approval, sort_keys=True, separators=(",", ":"),
                              ensure_ascii=True).encode("ascii")
    files = {
        "approval.json": approval_raw,
        "installation.json": installation_raw,
        "runtime.seal": seal_raw,
        "manifest.json": evidence["manifest.json"],
        INDEX: evidence[INDEX],
        BUNDLE: evidence[BUNDLE],
    }
    for name, data in files.items():
        install_admin_bytes(
            UPDATE_RECEIPT / name, data, sha(data), mode=0o640, gid=updater.pw_gid)
    return {"instance": instance, "approval_sha256": sha(approval_raw)}


def _system_service_state(name):
    systemctl = system_tool("systemctl")
    require(systemctl is not None, "缺少 systemctl。")
    try:
        result = subprocess.run(
            [str(systemctl), "--no-ask-password", "--no-pager", "show",
             "--property=MainPID", "--property=ActiveState", name],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True, timeout=30, env=dict(ENV))
    except (OSError, subprocess.SubprocessError) as exc:
        raise Blocked(f"无法读取 {name} 状态：{type(exc).__name__}。") from None
    require(result.returncode == 0, f"systemd 无法读取 {name} 状态。")
    values = {}
    for line in result.stdout.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key] = value
    try:
        pid = int(values["MainPID"])
    except (KeyError, ValueError):
        raise Blocked(f"{name} 返回了无效的主进程状态。") from None
    require(pid >= 0 and values.get("ActiveState") in {
        "active", "activating", "deactivating", "inactive", "failed", "reloading"},
        f"{name} 返回了无法识别的 systemd 状态。")
    return pid, values["ActiveState"]


def _wait_system_service(name, *, active, timeout):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            pid, state = _system_service_state(name)
            if active and pid > 0 and state == "active":
                return pid
            if not active and pid == 0 and state in {"inactive", "failed"}:
                return 0
            last = f"MainPID={pid}，ActiveState={state}"
        except Blocked as exc:
            last = str(exc)
        time.sleep(0.3)
    raise Blocked(f"{name} 未达到预期状态（{last or '无状态'}）；不会打开入口。")


def stop_pivot_service():
    systemctl = system_tool("systemctl")
    require(systemctl is not None, "缺少 systemctl。")
    _run_control([str(systemctl), "stop", "pivot2-v1.service"],
                 "停止首次初始化服务以建立受控更新槽", timeout=90)
    _wait_system_service("pivot2-v1.service", active=False, timeout=45)


def start_pivot_service(name, *, timeout=45):
    systemctl = system_tool("systemctl")
    require(systemctl is not None, "缺少 systemctl。")
    _run_control([str(systemctl), "start", name], f"启动 {name}", timeout=200)
    return _wait_system_service(name, active=True, timeout=timeout)


def install_update_manager_files(args, profile_sha256):
    unit_raw = updater_unit(UPDATE_PROFILE, profile_sha256).encode("ascii")
    rule_raw = updater_polkit_rule().encode("ascii")
    args._polkit_rule = write_updater_polkit_rule(rule_raw, sha(rule_raw))
    install_admin_bytes(UPDATER_UNIT, unit_raw, sha(unit_raw), mode=0o644)
    args._updater_unit = unit_raw
    return unit_raw, rule_raw


def replace_managed_service_unit(args, base, service, pin, profile_sha256):
    """Replace only the exact unmanaged unit this installer created moments ago."""
    old = service_unit(base, service.pw_uid, service.pw_gid, pin,
                       guard_python=PYTHON_BIN).encode("ascii")
    current = read_owned_bytes(SYSTEM_UNIT, 0, 0, MIB, {0o644})
    require(current == old, "原服务单元已被其他操作修改，拒绝替换为受控更新单元。")
    # The controller draft binds the portable unit. Apply host mount policy only to systemd.
    run_as_user(["/usr/bin/mkdir", "-p", base / BUN_CACHE], service.pw_uid, service.pw_gid,
                "准备 Magpie 下载缓存目录")
    new = service_unit(base, service.pw_uid, service.pw_gid, pin, guard_python=PYTHON_BIN,
                       managed=(UPDATE_PROFILE, profile_sha256), isolate_cache=True).encode("ascii")
    temporary = SYSTEM_UNIT.with_name(f".{SYSTEM_UNIT.name}.{secrets.token_hex(6)}")
    try:
        install_owned_bytes(temporary, new, 0, 0, 0o644)
        require(read_owned_bytes(SYSTEM_UNIT, 0, 0, MIB, {0o644}) == old,
                "原服务单元在替换前发生变化。")
        os.replace(temporary, SYSTEM_UNIT)
        args._managed_unit = new
        directory = os.open(SYSTEM_UNIT.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
    require(read_owned_bytes(SYSTEM_UNIT, 0, 0, MIB, {0o644}) == new,
            "受控更新服务单元写入后校验失败。")
    return new


def _run_update_initializer(args, service_group, updater, approval_sha256):
    command = [
        UPDATER_PYTHON, "-I", "-B", UPDATER_CODE / "deploy/initialize_github_update.py",
        "--profile", UPDATE_PROFILE, "--profile-sha256", args._update_profile_sha256,
        "--receipt", UPDATE_RECEIPT, "--approval-sha256", approval_sha256,
    ]
    env = _updater_environment(updater)
    token = _host_read_token()
    if token:
        env["GH_TOKEN"] = token
    return run_as_user(
        command, updater.pw_uid, updater.pw_gid,
        "初始化同版本受控更新槽",
        cwd=UPDATER_CODE, env=env,
        timeout=900, groups=(service_group.gr_gid,))


def _verify_update_slot(base, service, service_group, updater, pin, profile_sha256, evidence,
                        instance):
    doc = json.loads(evidence[INDEX], object_pairs_hook=_object)
    build_id = doc["commit"]
    root = physical(UPDATER_ROOT)
    info = root.lstat()
    require(stat.S_ISDIR(info.st_mode) and not stat.S_ISLNK(info.st_mode)
            and root.resolve(strict=True) == root
            and info.st_uid == updater.pw_uid and info.st_gid == service_group.gr_gid
            and stat.S_IMODE(info.st_mode) == 0o710 and not _overlap(base, root),
            "受控更新槽根目录必须是更新账号所有、服务组 0710、且不与应用根重叠的真实目录。")
    lock = (root / "lock").lstat()
    require(stat.S_ISREG(lock.st_mode) and lock.st_nlink == 1 and lock.st_size == 0
            and lock.st_uid == updater.pw_uid and lock.st_gid == updater.pw_gid
            and stat.S_IMODE(lock.st_mode) == 0o600,
            "受控更新槽锁文件的归属或权限不符合要求。")
    for name, uid, gid, modes in (
        ("state.json", updater.pw_uid, updater.pw_gid, {0o600}),
        ("admission.json", updater.pw_uid, service_group.gr_gid, {0o640}),
        ("controller/pivot2-v1.service", updater.pw_uid, updater.pw_gid, {0o600}),
    ):
        read_owned_bytes(root / name, uid, gid, 2 * MIB, modes)
    release_dir = root / "releases" / build_id
    release_info = release_dir.lstat()
    require(stat.S_ISDIR(release_info.st_mode) and not stat.S_ISLNK(release_info.st_mode)
            and release_info.st_uid == updater.pw_uid and release_info.st_gid == service_group.gr_gid
            and stat.S_IMODE(release_info.st_mode) == 0o750,
            "受控更新槽没有本次正式版本的发布目录。")
    for name, mode in (("releases", 0o710), ("rpc", 0o750), ("controller", 0o700)):
        item = root / name
        info = item.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == updater.pw_uid
                and (info.st_gid == updater.pw_gid if name == "controller"
                     else info.st_gid == service_group.gr_gid)
                and stat.S_IMODE(info.st_mode) == mode,
                f"受控更新槽目录 {name} 的归属或权限不符合要求。")
    current = root / "current"
    require(current.is_symlink() and os.readlink(current) == f"releases/{build_id}",
            "受控更新槽的 current 未指向本次正式版本。")
    draft = read_owned_bytes(root / "controller/pivot2-v1.service",
                             updater.pw_uid, updater.pw_gid, MIB, {0o600})
    expected = service_unit(base, service.pw_uid, service.pw_gid, pin, guard_python=PYTHON_BIN,
                            managed=(UPDATE_PROFILE, profile_sha256)).encode("ascii")
    require(draft == expected, "同版本受控更新槽生成的单元与本机绑定不一致。")
    admission = json.loads(read_owned_bytes(
        root / "admission.json", updater.pw_uid, service_group.gr_gid, 4096, {0o640}),
        object_pairs_hook=_object)
    require(admission.get("install_id") == instance
            and admission.get("build_id") == build_id and admission.get("phase") == "active"
            and admission.get("schema") == "0005",
            "受控更新槽的初始准入记录与本次实例不一致。")
    return doc


def attach_update_slot(args, base, service, service_group, updater, pin, evidence):
    """Provision the same-version controller slot after verified first initialization."""
    require(os.geteuid() == 0 and uses_update_slot(args), "只有正式受控首装可建立更新槽。")
    base = physical(base)
    doc = json.loads(evidence[INDEX], object_pairs_hook=_object)
    worker_protocol = doc["manifest"]["worker_protocol"]
    require(number(worker_protocol, 2**31 - 1) and doc["manifest"]["schema"] == "0005",
            "正式版更新协议或数据库版本不受本首装支持。")
    prepare_update_directories(service_group, updater)

    inspection_password, inspected = provision_instance_database(args, base, service)
    verification_password, verified = provision_instance_database(
        args, base, service, create_reader=True)
    require(inspection_password is None and verification_password not in (None, "")
            and inspected["schema"] == verified["schema"] == "0005",
            "更新控制器只读数据库准备失败。")
    dsn = (f"postgresql://{UPDATER_DB_ROLE}:{quote(verification_password, safe='')}"
           f"@127.0.0.1:{args.port + 1}/postgres")
    db_description = json.dumps(
        {"dsn": dsn, "data_directory": str(base / "state/postgres")},
        sort_keys=True, separators=(",", ":")).encode("ascii")
    install_owned_bytes(UPDATER_DB_DESCRIPTION, db_description, updater.pw_uid, updater.pw_gid, 0o600)

    instance_raw = read_owned_bytes(base / "state/instance", service.pw_uid, service.pw_gid,
                                    1024, {0o600}).strip()
    try:
        instance = instance_raw.decode("ascii")
    except UnicodeError:
        raise Blocked("首次实例标识不是 ASCII。") from None
    require(matches(r"[0-9a-f]{32}", instance), "首次实例标识无效。")
    base_digest = doc["foundation"]["base_sha256"]
    require(matches(SHA, base_digest), "正式发行未绑定运行基础摘要。")
    host = {
        "installation": instance,
        "app_base": str(base),
        "release_root": str(UPDATER_ROOT),
        "controller_uid": updater.pw_uid,
        "app_uid": service.pw_uid,
        "sharing_gid": service_group.gr_gid,
        "public_origin": args.origin,
        "base_digest": base_digest,
        "db_description": str(UPDATER_DB_DESCRIPTION),
    }
    profile_raw, profile_sha256 = prepare_update_profile(args, host, updater, service_group)
    install_admin_bytes(UPDATE_PROFILE, profile_raw, profile_sha256,
                        mode=0o640, gid=service_group.gr_gid)
    args._update_profile_sha256 = profile_sha256
    args._update_instance = instance
    receipt = write_update_receipt(base, service, updater, pin, evidence, profile_sha256, worker_protocol)
    args._update_instance = receipt["instance"]

    stop_pivot_service()
    # initialize() verifies, stages and rechecks before committing under its own lock.
    _run_update_initializer(args, service_group, updater, receipt["approval_sha256"])
    _verify_update_slot(base, service, service_group, updater, pin, profile_sha256, evidence,
                        instance)
    unit_raw, rule_raw = install_update_manager_files(args, profile_sha256)
    replace_managed_service_unit(args, base, service, pin, profile_sha256)

    systemctl = system_tool("systemctl")
    require(systemctl is not None, "缺少 systemctl。")
    _run_control([str(systemctl), "daemon-reload"], "重新加载 systemd 配置", timeout=45)
    _run_control([str(systemctl), "enable", "pivot2-v1-updater.service"],
                 "启用受控更新控制器", timeout=45)
    # Use the same authorization path as a Web update for the first managed start.
    run_as_user([systemctl, "--no-ask-password", "start", "pivot2-v1.service"],
                updater.pw_uid, updater.pw_gid, "通过更新账号启动 Pivot", timeout=190,
                groups=(service_group.gr_gid,))
    start_pivot_service("pivot2-v1-updater.service")
    rpc = UPDATER_ROOT / "rpc/release.sock"
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            info = rpc.lstat()
            if stat.S_ISSOCK(info.st_mode) and info.st_uid == updater.pw_uid \
                    and info.st_gid == service_group.gr_gid \
                    and stat.S_IMODE(info.st_mode) == 0o660:
                break
        except FileNotFoundError:
            pass
        _system_service_state("pivot2-v1-updater.service")
        time.sleep(0.25)
    else:
        raise Blocked("受控更新控制器未发布受保护的本地 RPC 套接字。")
    time.sleep(1)
    _wait_system_service("pivot2-v1.service", active=True, timeout=5)
    _wait_system_service("pivot2-v1-updater.service", active=True, timeout=5)
    return {"profile_sha256": profile_sha256, "updater_unit_sha256": sha(unit_raw),
            "polkit_rule_sha256": sha(rule_raw), "instance": instance}


def check_systemd():
    require(Path("/run/systemd/system").is_dir(),
            "未检测到运行中的 systemd（PID 1）。安装器可以安装 systemd 软件包，但不能在本次运行中把 init "
            "替换为 PID 1，也不会自动重启主机；请在已由 systemd 启动的服务器或容器运行。")
    return "systemd 正在运行"


def check_unix_socket(args):
    if args.mode not in ("cloud", "intranet-http"):
        return "本机模式不需要 Unix 套接字"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM):
            pass
    except OSError:
        raise Blocked("内网模式需要受保护的 Unix 套接字，当前主机不支持；不会改用可远程访问的 TCP。") from None
    return "支持 AF_UNIX 流套接字（仅检查能力，未修改入口）"


def check_ports(args):
    require(type(args.port) is int and 10000 <= args.port <= 65532, "端口须在 10000 至 65532 之间。")
    occupied = []
    for port in range(args.port, args.port + 4):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.bind(("127.0.0.1", port))
        except OSError:
            occupied.append(port)
    require(not occupied, f"本机端口 {', '.join(map(str, occupied))} 不可用；不会停止现有服务。")
    return f"{args.port}-{args.port + 3} 可用于本机私有服务"


def check_ingress_uid(args, *, allow_create=False):
    if args.mode != "intranet-http":
        return "当前模式不需要独立入口 UID"
    requested = getattr(args, "ingress_uid", None)
    if requested is not None:
        require(type(requested) is int and 1 <= requested <= 2**31 - 1,
                "入口账号 UID 必须是非零整数。")
    service_group, service = _validate_service_identity(SERVICE_ACCOUNT, SERVICE_ACCOUNT)
    ingress_group, ingress = _validate_service_identity(
        INGRESS_ACCOUNT, INGRESS_ACCOUNT, requested)
    _require_distinct_identities((SERVICE_ACCOUNT, INGRESS_ACCOUNT, UPDATER_ACCOUNT))
    missing = []
    if service_group is None or service is None:
        missing.append(f"专用非 root 账号 {SERVICE_ACCOUNT} 及隔离组")
    if ingress_group is None or ingress is None:
        missing.append(f"专用非 root 入口账号 {INGRESS_ACCOUNT} 及主组")
    if missing:
        message = f"将创建{'、'.join(missing)}，并把 {INGRESS_ACCOUNT} 加入 {SERVICE_ACCOUNT} 组"
        if allow_create:
            raise Planned(message)
        raise Blocked(f"{message}；正式安装会自动完成。")
    require(service.pw_uid != ingress.pw_uid,
            "入口账号必须独立于 Pivot 服务账号，不能复用同一 UID。")
    try:
        allowed = service_group.gr_gid in os.getgrouplist(ingress.pw_name, ingress.pw_gid)
    except OSError:
        allowed = False
    if not allowed:
        if allow_create:
            raise Planned(f"将把专用入口账号 {INGRESS_ACCOUNT} 加入服务组 {SERVICE_ACCOUNT}")
        raise Blocked(f"入口账号 {INGRESS_ACCOUNT} 不属于服务组 {SERVICE_ACCOUNT}。")
    return (f"{INGRESS_ACCOUNT} (UID {ingress.pw_uid})，已加入独立服务组 "
            f"{SERVICE_ACCOUNT} (GID {service_group.gr_gid})")


def check_native_magpie_path(args):
    path = getattr(args, "native_magpie_path", None)
    if path is None:
        return "不启用同源原生 Magpie 嵌入"
    require(args.mode == "intranet-http" and path == "/magpie/",
            "--native-magpie-path 仅用于 intranet-http，且只接受精确值 /magpie/。")
    return "仅本实例允许在 /pivot2/ 中嵌入同源 /magpie/"


def check_feedback_repository(args):
    repo = feedback_repository(getattr(args, "feedback_repository", ""))
    return f"启用私有 GitHub 反馈仓库 {repo}" if repo else "不启用 GitHub 反馈发布"


def check_magpie_source(args, *, allow_download=False):
    path = getattr(args, "magpie", None)
    if not path:
        if getattr(args, "offline", None) or getattr(args, "snapshot", None):
            raise Blocked("离线或内网快照模式须提供从批准来源独立取得的官方 Magpie 文件 (--magpie)。")
        if allow_download:
            raise Planned(f"将从 {MAGPIE} 下载锁定 v0.1.5565，并校验 {MAGPIE_SIZE} 字节与 SHA-256")
        return "将在下载阶段从锁定官方地址取得并校验 Magpie"
    path = Path(path)
    try:
        with local_file(path) as stream:
            size = os.fstat(stream.fileno()).st_size
            require(size == MAGPIE_SIZE,
                    f"Magpie 大小不符：锁定 v0.1.5565 为 {MAGPIE_SIZE} 字节，实际 {size} 字节。")
            actual = stream_sha256(stream)
    except FileNotFoundError:
        raise Blocked(f"官方 Magpie 文件不存在：{path}") from None
    except Blocked:
        raise
    except OSError:
        raise Blocked(f"官方 Magpie 文件不可读取或路径含链接：{path}。") from None
    require(actual == MAGPIE_SHA,
            f"Magpie 摘要不符：锁定 v0.1.5565 为 {MAGPIE_SHA}，实际 {actual}；"
            "不会改用其他本机版本。")
    return f"锁定官方 v0.1.5565；{path} 的大小与 SHA-256 一致"


def check_stable_inputs(args):
    version = getattr(args, "version", None)
    commit = getattr(args, "build_commit", None)
    tree = getattr(args, "build_tree", None)
    pinned = getattr(args, "bootstrap_sha256", None)
    require(matches(VERSION, version) and matches(r"[0-9a-f]{40}", commit)
            and matches(r"[0-9a-f]{40}", tree) and matches(SHA, pinned),
            "正式版须提供已独立核准的版本、40 位 commit、40 位 tree 和引导器 SHA-256。")
    require(pinned == sha(Path(__file__).read_bytes()),
            "当前引导器与管理员独立核准的 --bootstrap-sha256 不一致；立即停止。")
    return f"{version}，commit {commit}，tree {tree}；本地批准摘要一致（发行证据仍由 --check 核验）"


def check_admin_file(path, pinned, label, maximum, *, executable=False):
    require(path is not None and matches(SHA, pinned),
            f"缺少独立核准的 {label} 路径或 SHA-256；正式版不会登录 GitHub 或降级到其他验证器。")
    path = Path(path)
    try:
        with regular(path, admin=True, maximum=maximum) as (fd, info):
            require(info["sha256"] == pinned, f"{label} 的 SHA-256 与独立核准值不符。")
            require(not executable or os.fstat(fd).st_mode & 0o111, f"{label} 不可执行：{path}。")
    except FileNotFoundError:
        raise Blocked(f"{label} 不存在：{path}") from None
    except Blocked as exc:
        raise Blocked(f"{label} 未通过管理员独占路径校验：{exc}") from None
    except OSError:
        raise Blocked(f"{label} 不存在、含链接或其父路径未由管理员独占保护：{path}。") from None
    return f"{path}（受管理员保护，SHA-256 与独立批准一致）"


def secure_mkdirs(path, mode=0o755):
    path = physical(Path(path))
    missing = []
    current = path
    while not current.exists():
        missing.append(current)
        current = current.parent
    require(current.is_dir() and current.resolve() == current and current.stat().st_mode & 0o022 == 0,
            f"目录 {current} 不是受保护的真实目录，拒绝在其下创建运行文件。")
    for directory in reversed(missing):
        directory.mkdir(mode=mode)
        directory.chmod(mode)
        os.chown(directory, 0, 0)
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and info.st_mode & 0o022 == 0,
            f"目录 {path} 不是管理员独占保护的真实目录。")
    return path


def install_admin_bytes(target, data, expected, *, mode, gid=0):
    target = physical(Path(target))
    require(len(data) <= 256 * MIB and sha(data) == expected, "待安装受信字节与批准摘要不符。")
    require(type(gid) is int and 0 <= gid < 2**31, "受信文件的属组无效。")
    secure_mkdirs(target.parent)
    try:
        destination = target.lstat()
    except FileNotFoundError:
        destination = None
    if destination is not None:
        require(stat.S_ISREG(destination.st_mode) and destination.st_uid == 0
                and destination.st_nlink == 1 and not destination.st_mode & 0o022,
                f"{target} 已存在且不是管理员独占文件，拒绝覆盖。")
        with regular(target, admin=True) as (_, actual):
            require(actual["sha256"] == expected, f"{target} 已存在不同内容，拒绝覆盖。")
        os.chown(target, 0, gid, follow_symlinks=False)
        target.chmod(mode)
        return target
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    fd = os.open(target, flags, mode)
    try:
        os.fchown(fd, 0, gid)
        os.fchmod(fd, mode)
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            require(written > 0, f"写入 {target} 失败。")
            view = view[written:]
        os.fsync(fd)
    finally:
        os.close(fd)
    return target


def _polkit_root_gid(root_uid):
    """Production uses root_uid 0 and therefore group 0; tests inject their own uid."""
    return 0 if root_uid == 0 else os.getgid()


def _updater_polkit_components():
    parts = UPDATER_RULE.relative_to(Path("/")).parts
    require(parts and all(part and part not in (".", "..") for part in parts),
            "Polkit 规则路径无效。")
    return parts[:-1], parts[-1]


def _require_polkit_root_uid(root_uid):
    require(type(root_uid) is int and 0 <= root_uid < 2**31, "Polkit 规则 root UID 无效。")


def _check_polkit_ancestor(info, path, root_uid):
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == root_uid
            and not info.st_mode & 0o022,
            f"Polkit 规则路径的祖先 {path} 不是 root 独占保护的目录。")


def _check_polkit_rule_directory(info, path, root_uid):
    require(stat.S_ISDIR(info.st_mode), f"Polkit 规则路径 {path} 不是目录。")
    mode = stat.S_IMODE(info.st_mode)
    gid = _polkit_root_gid(root_uid)
    if info.st_uid == root_uid and info.st_gid == gid and mode == 0o755:
        return
    try:
        account = pwd.getpwnam("polkitd")
    except KeyError:
        account = None
    if account is not None and account.pw_uid != 0:
        if mode == 0o700 and info.st_uid == account.pw_uid and info.st_gid == gid:
            return
        # Ubuntu 24.04 keeps the directory root-owned and grants polkitd read/search only.
        if mode == 0o750 and info.st_uid == root_uid and info.st_gid == account.pw_gid:
            return
    raise Blocked(f"Polkit 规则目录 {path} 需要 root:root 0755、root:polkitd 0750 或 polkitd:root 0700。")


def _open_polkit_root(root):
    try:
        return os.open(str(root), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        raise Blocked(f"Polkit 规则根目录不存在或不是真实目录：{root}") from None


O_TMPFILE = 0x410000
AT_EMPTY_PATH = 0x1000
_ACTIVE_LSMS = Path("/sys/kernel/security/lsm")
_SELINUX_ENFORCE = Path("/sys/fs/selinux/enforce")
_PolkitReceipt = namedtuple("_PolkitReceipt", "data identity pin")


def _open_polkit_rule_directory(root, root_uid):
    """Open and validate the full Polkit rule directory chain one dirfd at a time."""
    directories, target_name = _updater_polkit_components()
    directory_fd = _open_polkit_root(root)
    try:
        _check_polkit_ancestor(os.fstat(directory_fd), root, root_uid)
        current = root
        for index, component in enumerate(directories):
            require(component not in (".", "..") and component, "Polkit 规则路径含无效组件。")
            current = current / component
            try:
                child = os.open(component,
                                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                dir_fd=directory_fd)
            except OSError:
                raise Blocked(f"Polkit 规则目录不存在、不是真实目录或不可访问：{current}") from None
            os.close(directory_fd)
            directory_fd = child
            info = os.fstat(directory_fd)
            if index == len(directories) - 1:
                _check_polkit_rule_directory(info, current, root_uid)
            else:
                _check_polkit_ancestor(info, current, root_uid)
        directory_info = os.fstat(directory_fd)
        target = root.joinpath(*directories, target_name)
        return directory_fd, target, target_name, directory_info
    except BaseException:
        try:
            os.close(directory_fd)
        except OSError:
            pass
        raise


def open_updater_polkit_rule_tmpfile(directory_fd):
    """Create the rule as one anonymous O_TMPFILE inode; fail closed without a named fallback."""
    require(sys.platform == "linux",
            "仅在 Linux 上支持以 O_TMPFILE 写入 Polkit 规则，不退回命名暂存文件。")
    require(type(directory_fd) is int and directory_fd >= 0, "Polkit 规则目录 fd 无效。")
    try:
        return os.open(".", os.O_RDWR | O_TMPFILE | os.O_CLOEXEC, 0o600,
                       dir_fd=directory_fd)
    except OSError as exc:
        raise Blocked(f"无法在 Polkit 规则目录创建匿名 O_TMPFILE 文件：{exc}") from None


def publish_updater_polkit_rule(anonymous_fd, directory_fd, target_name):
    """Atomically bind the anonymous inode with linkat(AT_EMPTY_PATH); never overwrite."""
    require(sys.platform == "linux",
            "仅在 Linux 上支持以 linkat(AT_EMPTY_PATH) 原子发布 Polkit 规则，不降级为其他方式。")
    require(type(anonymous_fd) is int and anonymous_fd >= 0
            and type(directory_fd) is int and directory_fd >= 0
            and isinstance(target_name, str) and target_name
            and target_name not in (".", "..") and "/" not in target_name,
            "Polkit 规则发布参数无效。")
    try:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        linkat = libc.linkat
        linkat.restype = ctypes.c_int
        linkat.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                           ctypes.c_char_p, ctypes.c_int]
    except (OSError, AttributeError, TypeError) as exc:
        raise Blocked(f"当前系统不支持 linkat(AT_EMPTY_PATH) 原子发布 Polkit 规则：{exc}") from None
    ctypes.set_errno(0)
    result = linkat(anonymous_fd, b"", directory_fd, os.fsencode(target_name),
                    AT_EMPTY_PATH)
    if result == 0:
        return
    error = ctypes.get_errno()
    if error == errno.EEXIST:
        raise Blocked("Polkit 规则已存在，拒绝覆盖。")
    raise Blocked(f"Polkit 规则原子发布失败（linkat：{os.strerror(error)}）。")


def fsync_updater_polkit_directory(directory_fd):
    """Sync the directory entry bound by linkat; failure means published but unconfirmed."""
    os.fsync(directory_fd)


def _selinux_status_queries():
    import ctypes
    lib = ctypes.CDLL("libselinux.so.1", use_errno=True)
    enabled = lib.is_selinux_enabled
    enforcing = lib.security_getenforce
    for query in (enabled, enforcing):
        query.restype = ctypes.c_int
        query.argtypes = []
    return enabled, enforcing


def _require_kernel_mount(fd, mountpoint, fs_type):
    # Tie the check to the still-open file, not a pathname lookup or another mount.
    with open("/proc/self/fdinfo/{}".format(fd), "rb") as fdinfo:
        ids = [line.split()[1:] for line in fdinfo if line.startswith(b"mnt_id:")]
    require(len(ids) == 1 and len(ids[0]) == 1 and ids[0][0].isdigit(),
            "无法确认 SELinux 状态：无法识别已打开文件的挂载。")
    dev = os.fstat(fd).st_dev
    device = b"%d:%d" % (os.major(dev), os.minor(dev))
    matched = False
    with open("/proc/self/mountinfo", "rb") as mounts:
        for line in mounts:
            prefix, separator, suffix = line.partition(b" - ")
            fields, details = prefix.split(), suffix.split()
            if fields[:1] != ids[0]:
                continue
            require(not matched and separator and len(fields) >= 6 and len(details) == 3
                    and fields[2:5] == [device, b"/", mountpoint] and details[0] == fs_type,
                    "无法确认 SELinux 状态：挂载信息异常或文件系统类型不符。")
            matched = True
    require(matched, "无法确认 SELinux 状态：找不到已打开文件的挂载。")


def _active_lsms():
    with _ACTIVE_LSMS.open("rb") as active:
        _require_kernel_mount(active.fileno(), b"/sys/kernel/security", b"securityfs")
        value = active.read(4097)
    require(len(value) <= 4096 and re.fullmatch(rb"[a-zA-Z0-9_-]+(,[a-zA-Z0-9_-]+)*\n?", value),
            "无法确认 SELinux 状态：内核 LSM 清单无效。")
    return value.strip().split(b",")


def _kernel_selinux_mode():
    fd = os.open(str(_SELINUX_ENFORCE), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        require(stat.S_ISREG(os.fstat(fd).st_mode), "SELinux enforce 不是普通文件。")
        _require_kernel_mount(fd, b"/sys/fs/selinux", b"selinuxfs")
        raw = stream.read(3)
    require(raw in (b"0", b"0\n", b"1", b"1\n"), "内核 SELinux 强制状态无效。")
    return int(raw)


def _selinux_is_enforcing():
    try:
        active = b"selinux" in _active_lsms()
        enabled, enforcing = _selinux_status_queries()
        status = enabled()
        if not active and status == 0:
            return False  # Positive kernel evidence, not absence of selinuxfs.
        require(active and status == 1, "无法确认 SELinux 状态：内核与 libselinux 状态不一致。")
        # libselinux resolves the active selinuxfs mount; -1 (also when the
        # mount is hidden) is never interpreted as permissive or disabled.
        mode = enforcing()
        require(mode in (0, 1), "无法确认 SELinux 强制状态：selinuxfs 不可见或查询失败。")
        require(_kernel_selinux_mode() == mode, "无法确认 SELinux 强制状态：内核与 libselinux 读数不一致。")
        return mode == 1
    except (OSError, AttributeError, TypeError, ValueError) as exc:
        raise Blocked(f"无法确认 SELinux 状态，拒绝发布：{exc}") from None


def _load_selinux_library():
    import ctypes
    try:
        libselinux = ctypes.CDLL("libselinux.so.1", use_errno=True)
        matchpathcon = libselinux.matchpathcon
        fgetfilecon = libselinux.fgetfilecon
        freecon = libselinux.freecon
    except (OSError, AttributeError) as exc:
        raise Blocked(f"SELinux 已启用但无法加载或解析 libselinux：{exc}") from None
    try:
        matchpathcon.restype = ctypes.c_int
        matchpathcon.argtypes = [ctypes.c_char_p, ctypes.c_uint,
                                 ctypes.POINTER(ctypes.c_char_p)]
        fgetfilecon.restype = ctypes.c_int
        fgetfilecon.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_char_p)]
        freecon.restype = None
        freecon.argtypes = [ctypes.c_void_p]
    except (AttributeError, TypeError) as exc:
        raise Blocked(f"SELinux 已启用但无法配置 libselinux 核验接口：{exc}") from None
    return ctypes, matchpathcon, fgetfilecon, freecon


def verify_updater_polkit_rule_selinux(target, anonymous_fd):
    """When SELinux is enforcing, require the anonymous inode context to match final path."""
    if not _selinux_is_enforcing():
        return
    ctypes, matchpathcon, fgetfilecon, freecon = _load_selinux_library()
    expected = ctypes.c_char_p()
    current = ctypes.c_char_p()
    try:
        ctypes.set_errno(0)
        rc = matchpathcon(os.fsencode(str(target)), stat.S_IFREG | 0o644,
                          ctypes.byref(expected))
        if rc != 0 or not expected.value:
            error = ctypes.get_errno()
            detail = os.strerror(error) if error else "matchpathcon 返回 {}".format(rc)
            raise Blocked(
                f"SELinux 已启用但无法核验 Polkit 规则 {target} 的预期文件上下文（{detail}）；拒绝发布。")
        ctypes.set_errno(0)
        rc = fgetfilecon(anonymous_fd, ctypes.byref(current))
        if rc < 0 or not current.value:
            error = ctypes.get_errno()
            detail = os.strerror(error) if error else "fgetfilecon 返回 {}".format(rc)
            raise Blocked(
                f"SELinux 已启用但无法读取匿名 Polkit 规则文件的当前上下文（{detail}）；拒绝发布。")
        if expected.value != current.value:
            raise Blocked(
                f"SELinux 已启用但 Polkit 规则 {target} 的匿名文件上下文与预期不一致；拒绝发布。")
    finally:
        if expected.value is not None:
            freecon(ctypes.cast(expected, ctypes.c_void_p))
        if current.value is not None:
            freecon(ctypes.cast(current, ctypes.c_void_p))


def write_updater_polkit_rule(data, expected, *, root_dir=Path("/"), root_uid=0):
    """Write only /etc/polkit-1/rules.d/50-pivot2-v1-updater.rules without touching its directory."""
    require(isinstance(data, (bytes, bytearray)) and type(expected) is str
            and matches(SHA, expected) and len(data) <= MIB and sha(data) == expected,
            "Polkit 规则字节与批准摘要不符。")
    data = bytes(data)
    _require_polkit_root_uid(root_uid)
    root = Path(root_dir)
    require(root.is_absolute(), "Polkit 规则根目录必须是绝对路径。")
    directory_fd = None
    anonymous_fd = None
    pin = None
    try:
        directory_fd, target, target_name, _ = _open_polkit_rule_directory(root, root_uid)
        anonymous_fd = open_updater_polkit_rule_tmpfile(directory_fd)
        view = memoryview(data)
        while view:
            written = os.write(anonymous_fd, view)
            require(written > 0, "写入 Polkit 规则匿名文件失败。")
            view = view[written:]
        gid = _polkit_root_gid(root_uid)
        os.fchown(anonymous_fd, root_uid, gid)
        os.fchmod(anonymous_fd, 0o644)
        os.fsync(anonymous_fd)
        os.lseek(anonymous_fd, 0, os.SEEK_SET)
        chunks = []
        remaining = len(data) + 1
        while remaining > 0:
            chunk = os.read(anonymous_fd, min(MIB, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        actual = b"".join(chunks)
        require(len(actual) == len(data) and sha(actual) == expected,
                "Polkit 规则匿名文件回读摘要与批准值不符。")
        info = os.fstat(anonymous_fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == root_uid
                and info.st_gid == gid and stat.S_IMODE(info.st_mode) == 0o644
                and info.st_size == len(data),
                "Polkit 规则匿名文件的类型、属主、模式或长度不符合要求。")
        verify_updater_polkit_rule_selinux(target, anonymous_fd)
        pin = os.fdopen(os.dup(anonymous_fd), "rb")
        try:
            publish_updater_polkit_rule(anonymous_fd, directory_fd, target_name)
        except Blocked:
            raise
        except OSError as exc:
            if exc.errno == errno.EEXIST:
                raise Blocked(f"Polkit 规则已存在，拒绝覆盖：{target}") from None
            raise Blocked(f"无法原子发布 Polkit 规则 {target}：{exc}") from None
        try:
            fsync_updater_polkit_directory(directory_fd)
        except OSError as exc:
            raise Blocked(
                f"规则已发布但目录同步未确认：{target}（{type(exc).__name__}）；"
                "未按路径删除已发布文件。") from None
        receipt = _PolkitReceipt(data, (info.st_dev, info.st_ino), pin)
        pin = None  # ownership transfers to the install transaction
        return receipt
    except Blocked:
        raise
    except OSError as exc:
        raise Blocked(f"写入 Polkit 规则失败：{exc}") from None
    finally:
        if pin is not None:
            pin.close()
        if anonymous_fd is not None:
            try:
                os.close(anonymous_fd)
            except OSError:
                pass
        if directory_fd is not None:
            try:
                os.close(directory_fd)
            except OSError:
                pass


def _matches_polkit_receipt(directory_fd, name, receipt, uid, gid):
    if not isinstance(receipt, _PolkitReceipt):
        return False
    expected, identity, pin = receipt
    pinned = os.fstat(pin.fileno())
    if (pinned.st_dev, pinned.st_ino) != identity:
        return False
    entry = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
    if (entry.st_dev, entry.st_ino) != identity:
        return False
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        return (stat.S_ISREG(info.st_mode) and (info.st_dev, info.st_ino) == identity
                and info.st_nlink == 1 and info.st_uid == uid and info.st_gid == gid
                and stat.S_IMODE(info.st_mode) == 0o644 and info.st_size == len(expected)
                and stream.read(len(expected) + 1) == expected)


def remove_updater_polkit_rule(receipt, *, root_dir=Path("/"), root_uid=0):
    """Never unlink the public name after a check; claim it, then check again."""
    directory_fd = private_fd = None
    stage_name = None
    private_empty = False
    try:
        _require_polkit_root_uid(root_uid)
        root = Path(root_dir)
        require(root.is_absolute(), "Polkit 规则根目录必须是绝对路径。")
        directory_fd, target, name, directory = _open_polkit_rule_directory(root, root_uid)
        gid = _polkit_root_gid(root_uid)
        # Both approved root-owned layouts prevent writes by polkitd.
        if directory.st_uid != root_uid or stat.S_IMODE(directory.st_mode) == 0o700:
            raise Blocked("polkitd 所有的 0700 可变目录禁止按名删除；授权规则可能仍在。")
        require(receipt is not None and _matches_polkit_receipt(directory_fd, name, receipt, root_uid, gid),
                "规则不是本次发布的原件或内容已改变，保留规则文件。")
        # A second administrator may replace the public name after that check.
        # Capture it into a new private directory before deciding what to unlink.
        candidate = ".pivot-rollback-" + secrets.token_hex(16)
        os.mkdir(candidate, 0o700, dir_fd=directory_fd)
        stage_name = candidate
        private_empty = True
        private_fd = os.open(candidate, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory_fd)
        os.rename(name, "rule", src_dir_fd=directory_fd, dst_dir_fd=private_fd)
        private_empty = False
        try:
            require(_matches_polkit_receipt(private_fd, "rule", receipt, root_uid, gid),
                    "回滚时目录项被替换或内容已改变。")
        except (Blocked, OSError) as exc:
            # Restore without overwriting another concurrent replacement. If
            # restoration cannot be established, leave the claimed entry intact.
            try:
                os.link("rule", name, src_dir_fd=private_fd, dst_dir_fd=directory_fd,
                        follow_symlinks=False)
            except OSError:
                restored = False
            else:
                restored = True
            # Persist the claimed entry and its directory name. Even if the
            # first sync fails, try the second, but never promise durability.
            failed = []
            for label, fd in (("私有目录", private_fd), ("父目录", directory_fd)):
                try:
                    fsync_updater_polkit_directory(fd)
                except OSError as sync_error:
                    failed.append("{}：{}".format(label, sync_error))
            if failed:
                raise Blocked(f"{exc} 保全尚未持久确认（{'; '.join(failed)}）；请人工核查现场。")
            if not restored:
                raise Blocked(f"{exc} 未覆盖当前目录项；请核查保留的 {target.parent / candidate / 'rule'}。")
            os.unlink("rule", dir_fd=private_fd)
            private_empty = True
            fsync_updater_polkit_directory(private_fd)
            raise Blocked(f"{exc} 已保留并恢复目录项。")
        os.unlink("rule", dir_fd=private_fd)
        private_empty = True
        fsync_updater_polkit_directory(private_fd)
        os.rmdir(stage_name, dir_fd=directory_fd)
        stage_name = None
        fsync_updater_polkit_directory(directory_fd)
        return True
    except (Blocked, OSError, ValueError) as exc:
        print(f"回滚警告：未确认 Polkit 规则清理完成：{exc}", file=sys.stderr)
        return False
    finally:
        if private_fd is not None:
            os.close(private_fd)
        if private_empty and stage_name is not None:
            try:
                os.rmdir(stage_name, dir_fd=directory_fd)
                fsync_updater_polkit_directory(directory_fd)
            except OSError:
                print("回滚警告：临时目录清理或同步未确认。", file=sys.stderr)
        if directory_fd is not None:
            os.close(directory_fd)


def install_admin_file(source, target, expected, *, mode, gid=0):
    source = physical(Path(source))
    with regular(source, admin=True) as (fd, info):
        require(info["sha256"] == expected, f"待安装受信文件 {source} 的摘要已改变。")
        data = os.read(fd, info["size"] + 1)
        require(len(data) == info["size"], f"待安装受信文件 {source} 读取不完整。")
    return install_admin_bytes(target, data, expected, mode=mode, gid=gid)


def read_owned_bytes(path, uid, gid, maximum, modes):
    """Read one protected file after checking the exact owner and mode."""
    path = physical(Path(path))
    try:
        info = path.lstat()
    except FileNotFoundError:
        raise Blocked(f"受保护文件不存在：{path}") from None
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == uid
            and info.st_gid == gid and stat.S_IMODE(info.st_mode) in modes
            and 0 < info.st_size <= maximum, f"受保护文件的归属、权限或长度异常：{path}")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        live = os.fstat(fd)
        require((live.st_dev, live.st_ino) == (info.st_dev, info.st_ino)
                and stat.S_ISREG(live.st_mode) and live.st_nlink == 1,
                f"受保护文件在检查期间发生变化：{path}")
        with os.fdopen(os.dup(fd), "rb") as stream:
            data = stream.read(maximum + 1)
    finally:
        os.close(fd)
    require(len(data) == info.st_size, f"受保护文件读取不完整：{path}")
    return data


def install_owned_bytes(target, data, uid, gid, mode):
    """Create a new protected regular file with the exact intended owner and mode."""
    target = physical(Path(target))
    require(type(uid) is int and type(gid) is int and 0 <= uid < 2**31 and 0 <= gid < 2**31
            and type(mode) is int and 0 <= mode <= 0o777 and not mode & 0o022
            and len(data) <= 512 * MIB, "待创建受保护文件参数无效。")
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        os.fchown(fd, uid, gid)
        os.fchmod(fd, mode)
        view = memoryview(data)
        while view:
            count = os.write(fd, view)
            require(count > 0, f"写入受保护文件失败：{target}")
            view = view[count:]
        os.fsync(fd)
    except BaseException:
        try:
            os.unlink(target)
        except OSError:
            pass
        raise
    finally:
        os.close(fd)
    return target


def create_protected_dir(path, uid, gid, mode):
    path = physical(Path(path))
    parent = path.parent
    parent = physical(parent)
    info = parent.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
            f"受保护目录 {path} 的上级不可信：{parent}")
    require(not path.exists() and not path.is_symlink(), f"受保护目录已存在：{path}")
    os.mkdir(path, mode)
    os.chown(path, uid, gid)
    path.chmod(mode)
    return path


def _copy_plain_tree(source, target):
    """Copy only root-owned regular files/directories from verified snapshot input."""
    source = physical(Path(source))
    info = source.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
            f"待复制受审目录不可信：{source}")
    target.mkdir(mode=0o755)
    os.chown(target, 0, 0)
    target.chmod(0o755)
    for item in sorted(source.iterdir()):
        check = item.lstat()
        require(check.st_uid == 0 and not stat.S_ISLNK(check.st_mode) and not check.st_mode & 0o022,
                f"受审目录含有链接或非受信文件：{item}")
        destination = target / item.name
        if stat.S_ISDIR(check.st_mode):
            _copy_plain_tree(item, destination)
        elif stat.S_ISREG(check.st_mode) and check.st_nlink == 1 and check.st_size <= 512 * MIB:
            install_owned_bytes(destination, item.read_bytes(), 0, 0, 0o644)
        else:
            raise Blocked(f"受审目录含有不支持的文件类型：{item}")


def verify_root_tree(path, allowed_roots=()):
    """Prove a root-owned code/runtime tree cannot be changed by service accounts."""
    root = physical(Path(path))
    allowed = tuple(physical(Path(item)) for item in (root, *allowed_roots))
    pending = [root]
    while pending:
        current = pending.pop()
        info = current.lstat()
        if stat.S_ISLNK(info.st_mode):
            require(info.st_uid == 0, f"运行文件不是 root 只读保护：{current}")
            target = current.resolve(strict=True)
            target_info = target.stat()
            require(any(target == base or base in target.parents for base in allowed)
                    and target_info.st_uid == 0 and not target_info.st_mode & 0o022
                    and not target_info.st_mode & 0o6000
                    and (stat.S_ISREG(target_info.st_mode) or stat.S_ISDIR(target_info.st_mode)),
                    f"运行文件链接越出受信目录：{current}")
        else:
            require(info.st_uid == 0 and not info.st_mode & 0o022 and not info.st_mode & 0o6000,
                    f"运行文件不是 root 只读保护：{current}")
            if stat.S_ISDIR(info.st_mode):
                pending.extend(current.iterdir())
            else:
                require(stat.S_ISREG(info.st_mode), f"运行目录含有特殊文件：{current}")


def _extract_gh(archive, target):
    require(archive.stat().st_size == GH_ARCHIVE_SIZE, "固定 GitHub CLI 压缩包长度不符。")
    with archive.open("rb") as stream:
        require(stream_sha256(stream) == GH_ARCHIVE_SHA,
                "固定 GitHub CLI 压缩包 SHA-256 不符。")
    member = None
    with tarfile.open(archive, "r:gz") as package:
        for item in package:
            if item.name == GH_MEMBER:
                require(member is None and item.isfile() and not item.linkname
                        and 0 < item.size <= 64 * MIB, "GitHub CLI 压缩包成员异常。")
                member = item
    require(member is not None, "固定 GitHub CLI 压缩包缺少预期二进制。")
    with tarfile.open(archive, "r:gz") as package, package.extractfile(member) as source:
        write_verified(source, target, member.size, GH_SHA)
    target.chmod(0o500)
    return target


def _generate_sigstore_root(gh, target, work):
    home = work / "gh-home"
    home.mkdir(mode=0o700)
    env = dict(ENV, HOME=str(home), GH_CONFIG_DIR=str(home), GH_HOST="github.com",
               GH_NO_UPDATE_NOTIFIER="1", GH_PROMPT_DISABLED="1")
    with regular(gh, maximum=256 * MIB) as (fd, _):
        result = subprocess.run([str(gh), "attestation", "trusted-root"],
                                executable=f"/proc/self/fd/{fd}", pass_fds=(fd,),
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=45, env=env)
    require(result.returncode == 0 and 0 < len(result.stdout) <= 2 * MIB,
            "固定 GitHub CLI 无法取得官方 Sigstore 信任根（无需登录 GitHub）。")
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    require(lines and all(type(json.loads(line)) is dict for line in lines),
            "生成的 Sigstore 信任根格式异常。")
    with target.open("xb") as stream:
        stream.write(result.stdout)
    target.chmod(0o600)
    return target


def prepare_verifiers(args, work, *, persistent=False):
    provided = [getattr(args, k, None) for k in
                ("gh", "gh_sha256", "trusted_root", "trusted_root_sha256")]
    if any(value is not None for value in provided):
        require(all(value is not None for value in provided),
                "提供 GitHub CLI 时必须同时提供其 SHA-256、Sigstore 根及根 SHA-256。")
        check_admin_file(args.gh, args.gh_sha256, "GitHub 验证器 gh", 256 * MIB, executable=True)
        check_admin_file(args.trusted_root, args.trusted_root_sha256,
                         "Sigstore 信任根", 2 * MIB)
        args._managed_verifiers = False
        return False
    archive = work / "gh-release.tar.gz"
    with _github_download(GH_URL) as stream:
        write_verified(stream, archive, GH_ARCHIVE_SIZE, GH_ARCHIVE_SHA)
    gh = _extract_gh(archive, work / "gh")
    roots = _generate_sigstore_root(gh, work / "trusted-root.jsonl", work)
    if persistent:
        require(os.geteuid() == 0, "安装管理员级验证器需要 root 特权准备阶段。")
        target_gh = install_admin_bytes(
            MANAGED_GH, _read_private_file(gh, GH_SHA, 256 * MIB), GH_SHA, mode=0o755)
        roots_sha = path_sha256(roots)
        target_roots = install_admin_bytes(
            SIGSTORE_ROOT, _read_private_file(roots, roots_sha, 2 * MIB), roots_sha, mode=0o644)
        gh, roots = target_gh, target_roots
    args.gh = gh
    args.gh_sha256 = GH_SHA
    args.trusted_root = roots
    args.trusted_root_sha256 = path_sha256(roots)
    args._managed_verifiers = not persistent
    return True


def _read_private_file(path, expected, maximum):
    require(path is not None and matches(SHA, expected), "私有验证文件路径或摘要无效。")
    path = Path(path)
    require(path.is_absolute() and ".." not in path.parts,
            "私有验证文件参数无效。")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise Blocked(f"私有验证文件不存在：{path}") from None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                and not info.st_mode & 0o022 and 0 < info.st_size <= maximum,
                f"私有验证文件权限异常：{path}")
        data = stream.read(maximum + 1)
    require(len(data) == info.st_size and sha(data) == expected, f"私有验证文件摘要不符：{path}")
    return data


def check_private_file(path, expected, label, maximum, *, executable=False):
    data = _read_private_file(path, expected, maximum)
    if executable:
        mode = Path(path).lstat().st_mode
        require(mode & 0o111, f"{label} 不可执行：{path}")
    return f"{path}（安装器本次取得的私有文件，{len(data)} 字节，SHA-256 一致）"


def add_stable_checks(report, args):
    if not native_mode(args):
        return
    report.run("正式版参数", lambda: check_stable_inputs(args))
    verifier_check = check_private_file if getattr(args, "_managed_verifiers", False) else check_admin_file
    report.run("GitHub 验证器 gh",
               lambda: verifier_check(getattr(args, "gh", None), getattr(args, "gh_sha256", None),
                                      "GitHub 验证器 gh", 256 * MIB, executable=True))
    report.run("Sigstore 信任根",
               lambda: verifier_check(getattr(args, "trusted_root", None),
                                      getattr(args, "trusted_root_sha256", None),
                                      "Sigstore 信任根", 2 * MIB))


def host_preflight(args):
    """Compatibility name for the read-only host plan used by the one-shot installer."""
    return plan_host(args)


def check_privilege_for_install():
    if os.geteuid() == 0:
        return "将在受信特权阶段完成后永久降权至非 root 服务账号"
    raise Planned("正式安装请使用 sudo 启动；root 只做系统准备，随后自动降权")


def check_automatic_dependencies(args):
    missing = []
    if not ca_store_available():
        missing.append("CA 证书")
    if not all(system_tool(name) is not None for name in ("useradd", "groupadd", "usermod")):
        missing.append("专用账号工具")
    if system_tool("systemctl") is None:
        missing.append("systemd 命令")
    if not native_mode(args) and system_tool("openssl") is None:
        missing.append("OpenSSL")
    if missing:
        manager = package_manager()
        require(manager is not None,
                f"缺少 {', '.join(missing)}，且系统没有 apt-get、dnf 或 yum 可自动补齐。")
        raise Planned(f"将通过 {manager} 补齐：{', '.join(missing)}")
    return "CA 证书、账号工具、systemd 命令及本模式所需签名工具已就绪"


def check_accounts_plan():
    group, service = _validate_service_identity(SERVICE_ACCOUNT, SERVICE_ACCOUNT)
    if group is None or service is None:
        raise Planned(f"将创建无登录 shell 的专用账号 {SERVICE_ACCOUNT} 及其隔离组")
    return f"{SERVICE_ACCOUNT} (UID {service.pw_uid}, GID {service.pw_gid}) 已存在"


def check_updater_account_plan(args):
    if not uses_update_slot(args):
        return "当前模式不需要安装更新控制器"
    _validate_service_identity(SERVICE_ACCOUNT, SERVICE_ACCOUNT)
    group, user = _validate_service_identity(UPDATER_ACCOUNT, UPDATER_ACCOUNT)
    _require_distinct_identities((SERVICE_ACCOUNT, INGRESS_ACCOUNT, UPDATER_ACCOUNT))
    if group is None or user is None:
        raise Planned(
            f"将创建无登录 shell 的专用账号 {UPDATER_ACCOUNT} 及其主组，并加入隔离服务组 {SERVICE_ACCOUNT}")
    service_group = _group_or_none(SERVICE_ACCOUNT)
    if service_group is None:
        raise Planned(f"将创建隔离服务组 {SERVICE_ACCOUNT}，再把 {UPDATER_ACCOUNT} 加入")
    try:
        member = service_group.gr_gid in os.getgrouplist(user.pw_name, user.pw_gid)
    except OSError:
        member = False
    if not member:
        raise Planned(f"将把现有账号 {UPDATER_ACCOUNT} 加入隔离服务组 {SERVICE_ACCOUNT}")
    return f"{UPDATER_ACCOUNT} (UID {user.pw_uid}, GID {user.pw_gid}) 已就绪"


def check_verifiers_plan(args):
    if not native_mode(args):
        return "非 GitHub 原生模式"
    values = [getattr(args, k, None) for k in ("gh", "gh_sha256", "trusted_root", "trusted_root_sha256")]
    if not any(value is not None for value in values):
        raise Planned(f"将下载固定 GitHub CLI v{GH_VERSION}，运行官方 TUF 获取 Sigstore 根；不登录 GitHub")
    return check_verifier_inputs(args)


def check_verifier_inputs(args):
    provided = [getattr(args, k, None) for k in
                ("gh", "gh_sha256", "trusted_root", "trusted_root_sha256")]
    require(all(value is not None for value in provided),
            "提供外部验证器时须同时提供 gh、其 SHA-256、Sigstore 根及其 SHA-256。")
    check_admin_file(args.gh, args.gh_sha256, "GitHub 验证器 gh", 256 * MIB, executable=True)
    check_admin_file(args.trusted_root, args.trusted_root_sha256, "Sigstore 信任根", 2 * MIB)
    return "用户提供的受保护 gh 与 Sigstore 信任根"


def plan_python(args):
    if uses_update_slot(args):
        found = installed_python()
        if found:
            return found
        raise Planned(
            f"将从 python-build-standalone 固定 {PYTHON_RELEASE} 构建自动取得 Python {PYTHON_VERSION}，"
            f"校验摘要后安装到 {PYTHON_HOME}，供受控启动与更新运行时使用")
    if getattr(args, "python", None) is not None or getattr(args, "python_sha256", None) is not None:
        return approved_python(args.python, args.python_sha256)
    found = installed_python()
    if found:
        return found
    raise Planned(
        f"将从 python-build-standalone 固定 {PYTHON_RELEASE} 构建自动取得 Python {PYTHON_VERSION}，"
        f"校验摘要后安装到 {PYTHON_HOME}")


def plan_postgres(args):
    if getattr(args, "pg_bin", None) is not None:
        return check_postgres(args)
    folder = pgserver_bin()
    if pg_home_present():
        require(PG_HOME.is_dir() and not PG_HOME.is_symlink() and _postgres_tools_ready(folder),
                f"{PG_HOME} 已存在但不是可用的锁定 PostgreSQL 16；不会覆盖。")
        return f"将复用锁定的 pgserver：{folder}"
    raise Planned(
        f"将下载已锁定的 pgserver 0.1.4（及 fasteners、platformdirs、psutil）到 {PG_HOME}，"
        "校验 SHA-256 后提供 PostgreSQL 16；不改产品运行时依赖锁")


def check_service_registration():
    for path in UNIT_LOCATIONS:
        require(not path.exists() and not path.is_symlink(),
                f"{path} 已存在，拒绝覆盖或接管已有服务。")
    wants = Path("/etc/systemd/system/multi-user.target.wants/pivot2-v1.service")
    require(not wants.exists() and not wants.is_symlink(),
            f"{wants} 已存在，拒绝接管已有服务启用项。")
    require(not Path("/run/pivot2-v1").exists() and not Path("/run/pivot2-v1").is_symlink(),
            "/run/pivot2-v1 已被现有部署占用，拒绝接管。")
    return "systemd 单元名与运行目录未被占用"


def _overlap(first, second):
    first, second = Path(first), Path(second)
    return first == second or first in second.parents or second in first.parents


def check_update_registration(args):
    if not uses_update_slot(args):
        return "当前模式不自动登记更新控制器"
    protected = (UPDATER_CODE.parent, UPDATER_ROOT, UPDATER_PRIVATE, UPDATE_CONFIG)
    for path in protected:
        require(not path.exists() and not path.is_symlink(),
                f"更新控制路径 {path} 已存在，拒绝覆盖或接管已有部署。")
        require(not _overlap(args.root, path),
                f"应用安装根 {args.root} 与更新控制路径 {path} 重叠，无法保持两个独立目录。")
    require(not _overlap(args.root, UPDATER_RULE),
            f"应用安装根 {args.root} 与更新策略路径重叠。")
    require(not UPDATER_RULE.exists() and not UPDATER_RULE.is_symlink(),
            f"{UPDATER_RULE} 已存在，拒绝覆盖已有系统策略。")
    for path in UPDATER_UNIT_LOCATIONS:
        require(not path.exists() and not path.is_symlink(),
                f"{path} 已存在，拒绝覆盖或接管已有更新服务。")
    wants = Path("/etc/systemd/system/multi-user.target.wants") / UPDATER_UNIT_NAME
    require(not wants.exists() and not wants.is_symlink(),
            f"{wants} 已存在，拒绝接管已有更新服务启用项。")
    return "更新控制器目录、单元名与受限 systemd 策略路径均未被占用"


def check_update_manager_plan(args):
    if not uses_update_slot(args):
        return "当前模式不需要更新控制器 systemd 权限"
    missing = []
    dbus_sock = Path("/run/dbus/system_bus_socket")
    if dbus_sock.exists() and not dbus_sock.is_socket():
        raise Blocked(f"{dbus_sock} 已存在但不是 Unix 套接字，拒绝接管 D-Bus 运行路径。")
    if not dbus_sock.is_socket():
        missing.append("D-Bus")
    if _polkit_daemon() is None:
        missing.append("Polkit")
    if missing:
        manager = package_manager()
        require(manager is not None,
                f"缺少 {'、'.join(missing)}，且系统没有 apt-get、dnf 或 yum 可自动补齐。")
        raise Planned(f"将通过 {manager} 安装并启动 {'、'.join(missing)}，用于只放行 pivot2-v1.service 的启停")
    return "D-Bus 与 Polkit 已就绪；将只登记 pivot2-v1.service 的最小启停策略"


def plan_host(args):
    """Read-only installation plan. Installable gaps are PLAN, hard constraints are BLOCKED."""
    report = Preflight()
    report.run("特权准备", check_privilege_for_install)
    report.run("平台", check_platform)
    report.run("运行时兼容性", check_runtime_compatibility)
    report.run("版本格式", lambda: check_version(args))
    report.run("入口域名", lambda: check_origin(args))
    report.run("安装根", lambda: check_install_root(args))
    report.run("systemd", check_systemd)
    report.run("Unix 套接字", lambda: check_unix_socket(args))
    report.run("本机端口", lambda: check_ports(args))
    report.run("系统依赖", lambda: check_automatic_dependencies(args))
    report.run("Python 3.12", lambda: (
        plan_python(args)), lambda item: f"{item['source']}（Python 3.12 可隔离运行）"
               if isinstance(item, dict) else "安装器将为当前系统补齐")
    report.run("PostgreSQL 16", lambda: plan_postgres(args),
               lambda value: value if getattr(args, "pg_bin", None) is None
               else "外部 PostgreSQL 16 路径已核验")
    report.run("服务账号", check_accounts_plan)
    report.run("更新控制器账号", lambda: check_updater_account_plan(args))
    report.run("专用入口 UID", lambda: check_ingress_uid(args, allow_create=True))
    report.run("原生 Magpie 嵌入", lambda: check_native_magpie_path(args))
    report.run("反馈发布仓库", lambda: check_feedback_repository(args))
    report.run("官方 Magpie", lambda: check_magpie_source(args, allow_download=True))
    report.run("隔离验收主机", lambda: check_candidate_acceptance(args))
    report.run("正式版参数", lambda: check_stable_inputs(args) if native_mode(args)
               else "非 GitHub 原生模式")
    report.run("GitHub 验证器与 Sigstore 根", lambda: check_verifiers_plan(args))
    report.run("服务登记", check_service_registration)
    report.run("更新槽登记", lambda: check_update_registration(args))
    report.run("更新控制器权限", lambda: check_update_manager_plan(args))
    return report


def check_host(args):
    if args.mode == "intranet-http":
        check_ingress_uid(args)
    check_unix_socket(args)
    check_systemd()
    check_ports(args)


def validate_install(args):
    require(sys.platform == "linux" and platform.machine() == "x86_64", "本候选仅支持 Linux x86_64。")
    require(matches(VERSION, args.version), "版本须为三段数字。")
    snapshot = getattr(args, "snapshot", None)
    stable = getattr(args, "github_stable", False)
    candidate = getattr(args, "github_candidate", None)
    native = native_mode(args)
    intranet = args.mode == "intranet-http"
    require((args.mode != "local") == bool(args.origin),
            "内网模式必须指定受审公司域名；本机模式不可使用域名。")
    require(candidate is not None or getattr(args, "candidate_run_id", None) is None,
            "--candidate-run-id 只用于隔离候选。")
    selected = int(bool(snapshot)) + int(bool(stable)) + int(candidate is not None)
    require(selected == (1 if intranet else 0),
            "公司内网 HTTP 只能从正式发行、隔离候选或受审快照中选一个来源。")
    supplied = [getattr(args, k, None) for k in ("build_commit", "build_tree", "bootstrap_sha256", "ingress_uid")]
    check_native_magpie_path(args)
    if native:
        require(not args.key and not args.key_sha256, "原生正式版不接受本地 Ed25519 公钥模式。")
        verifier = [getattr(args, k, None) for k in ("gh", "gh_sha256", "trusted_root", "trusted_root_sha256")]
        require(not any(value is not None for value in verifier) or all(value is not None for value in verifier),
                "外部 GitHub CLI/Sigstore 根参数必须成对提供；留空时由安装器固定版本自动取得。")
        if candidate is not None:
            check_candidate_acceptance(args)
            require(not stable, "正式版与隔离候选模式不能混用。")
    else:
        require(args.key and matches(SHA, args.key_sha256)
                and not any(getattr(args, field, None) is not None for field in (
                    "gh", "trusted_root", "gh_sha256", "trusted_root_sha256")), "缺少公钥或混入其他验证模式。")
    if intranet:
        require(all(matches(r"[0-9a-f]{40}", item) for item in supplied[:2])
                and matches(SHA, supplied[2]) and supplied[2] == sha(Path(__file__).read_bytes())
                and (supplied[3] is None or (number(supplied[3], 2**31 - 1)
                                             and supplied[3] > 0 and supplied[3] != os.geteuid())),
                "缺少独立批准的构建/引导器摘要，或接入 UID 无效。")
    else:
        require(not any(v is not None for v in supplied), "当前模式不可混用内网快照参数。")
    if args.origin:
        authority(args.origin, "http" if intranet else "https")
    if args.source:
        authority(args.source)
    feedback_repository(getattr(args, "feedback_repository", ""))
    require(args.root.is_absolute() and 10000 <= args.port <= 65532, "请提供绝对安装路径与有效端口。")
    if getattr(args, "python", None) is not None or getattr(args, "python_sha256", None) is not None:
        require(args.python is not None and matches(SHA, args.python_sha256),
                "显式指定 --python 时必须同时提供其 SHA-256。")


def persist_verifiers(args):
    require(os.geteuid() == 0 and getattr(args, "_managed_verifiers", False),
            "只有本次安装器自动取得的固定验证器才写入管理目录。")
    gh = install_admin_bytes(
        MANAGED_GH, _read_private_file(Path(args.gh), GH_SHA, 256 * MIB), GH_SHA, mode=0o755)
    root_sha = path_sha256(Path(args.trusted_root))
    roots = install_admin_bytes(
        SIGSTORE_ROOT, _read_private_file(Path(args.trusted_root), root_sha, 2 * MIB),
        root_sha, mode=0o644)
    args.gh, args.gh_sha256 = gh, GH_SHA
    args.trusted_root, args.trusted_root_sha256 = roots, root_sha
    args._managed_verifiers = False


def stage_external_magpie(args, tmp):
    if not getattr(args, "magpie", None):
        return
    target = tmp / "external-magpie"
    with local_file(Path(args.magpie)) as stream:
        write_verified(stream, target, MAGPIE_SIZE, MAGPIE_SHA)
    target.chmod(0o600)
    args.magpie = target


def staged_move(source, target):
    try:
        os.rename(source, target)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        shutil.move(str(source), str(target))


def finish_service_install(args, tmp, metadata, python, service):
    require(os.geteuid() == service.pw_uid and os.getegid() == service.pw_gid,
            "应用安装阶段没有运行在预定的专用服务账号下。")
    check_systemd()
    check_unix_socket(args)
    check_ports(args)
    check_install_root(args)
    check_native_magpie_path(args)
    check_feedback_repository(args)
    if args.mode == "intranet-http":
        check_ingress_uid(args)
    if getattr(args, "pg_bin", None) is not None:
        check_postgres(args)
    validate_snapshot(tmp / "app", metadata)
    verify_unpacked_tree(tmp / "app", metadata)
    magpie(args, tmp / "app", metadata["magpie_size"])
    args.magpie = tmp / "app/bin/magpie"
    check_magpie_source(args)
    if args.mode != "intranet-http":
        require(sys.stdin.isatty(), "首次需本人在独立终端设置登录密码，不要发给 AI。")
    base = args.root
    pg_bin = physical(args.pg_bin) if getattr(args, "pg_bin", None) is not None else base / BUNDLED_PG_BIN
    bootstrap_sha256 = getattr(args, "_bootstrap_sha256", None)
    staged_move(tmp / "app", base / "app")
    record = {"mode": args.mode, "origin": args.origin, "version": args.version,
              "port": args.port, "pg_bin": str(pg_bin), "build": metadata["build_id"],
              "tree": metadata["build_tree"], "sequence": metadata["sequence"]}
    feedback = feedback_repository(getattr(args, "feedback_repository", ""))
    if feedback:
        record["feedback_repository"] = feedback
    if args.mode == "intranet-http":
        record.update(ingress_uid=args.ingress_uid, manifest_sha256=sha((tmp / "manifest.json").read_bytes()))
        if getattr(args, "native_magpie_path", None) is not None:
            record["native_magpie_path"] = args.native_magpie_path
        encoded = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
        (base / "installation.json").write_bytes(encoded)
        pin = prepare_runtime(python, base, installation_sha256=sha(encoded),
                              bootstrap_sha256=bootstrap_sha256)
    else:
        pin = prepare_runtime(python, base, bootstrap_sha256=bootstrap_sha256)
        record["archive"] = metadata["archive_sha256"]
        (base / "installation.json").write_text(json.dumps(record))
    if getattr(args, "pg_bin", None) is None:
        verify_bundled_postgres(base)
    records = (("manifest.json", INDEX, BUNDLE) if native_mode(args)
               else ("manifest.sig", "manifest.json", "key.der"))
    for name in records:
        staged_move(tmp / name, base / name)
    activate(base, pin, "provision", provisioning=True, bootstrap_sha256=bootstrap_sha256)
    return pin


def run_service_install(args, tmp, metadata, python, service):
    args._bootstrap_sha256 = sha(Path(__file__).read_bytes())
    read_fd, write_fd = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(read_fd)
        code = 2
        try:
            drop_privileges(service.pw_uid, service.pw_gid)
            pin = finish_service_install(args, tmp, metadata, python, service)
            response = {"ok": True, "pin": pin}
            code = 0
        except Blocked as exc:
            response = {"ok": False, "error": str(exc)}
        except FileNotFoundError as exc:
            item = Path(exc.filename).name if exc.filename else "文件"
            response = {"ok": False, "error": f"缺少 {item}，请核对已授权的制品来源或本机依赖。"}
        except (OSError, ValueError, TypeError, KeyError, IndexError, subprocess.SubprocessError) as exc:
            response = {"ok": False, "error": f"本地安装环境异常（{type(exc).__name__}），未启动服务。"}
        except BaseException:
            response = {"ok": False, "error": "安装被中断，未启动服务。"}
        data = json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        try:
            while data:
                count = os.write(write_fd, data)
                require(count > 0, "安装结果写回失败。")
                data = data[count:]
        finally:
            os.close(write_fd)
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(code)
    os.close(write_fd)
    chunks = []
    while True:
        chunk = os.read(read_fd, 65536)
        if not chunk:
            break
        chunks.append(chunk)
    os.close(read_fd)
    _, status = os.waitpid(pid, 0)
    try:
        response = json.loads(b"".join(chunks))
    except (TypeError, ValueError):
        response = None
    require(os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0 and type(response) is dict
            and response.get("ok") is True and matches(SHA, response.get("pin")),
            response.get("error") if isinstance(response, dict) else "服务安装进程异常终止。")
    return response["pin"]


def quarantine_incomplete(base):
    if base.exists() and not base.is_symlink():
        failed = base.with_name(base.name + ".incomplete-" + os.urandom(6).hex())
        base.rename(failed)
        print(f"本次未完成的安装已隔离至 {failed}，没有修改已有站点。", file=sys.stderr)


def _rollback_failed_install(args, base, *, base_created, update_slot):
    """Undo only units and policy bytes created by this installer invocation."""
    systemctl = system_tool("systemctl")
    allowed = {
        "initial": getattr(args, "_initial_unit", None),
        "managed": getattr(args, "_managed_unit", None),
        "updater": getattr(args, "_updater_unit", None),
        "rule": getattr(args, "_polkit_rule", None),
    }
    stopped = True
    if systemctl is not None:
        for path, name, keys in (
            (UPDATER_UNIT, UPDATER_UNIT_NAME, ("updater",)),
            (SYSTEM_UNIT, "pivot2-v1.service", ("initial", "managed")),
        ):
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                data = path.read_bytes()
                if data not in {allowed[key] for key in keys if allowed[key] is not None}:
                    continue
                subprocess.run([str(systemctl), "disable", "--now", name],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=90, env=dict(ENV))
                pid, state = _system_service_state(name)
                if pid != 0 or state not in {"inactive", "failed"}:
                    stopped = False
                    print(f"回滚时未能停止 {name}；保留安装目录供排查。", file=sys.stderr)
                    continue
                if path.read_bytes() == data:
                    path.unlink()
            except (OSError, Blocked, subprocess.SubprocessError):
                stopped = False
                print(f"回滚时未能核对 {path}；保留可能仍在使用中的文件。", file=sys.stderr)
        if allowed["rule"] is not None:
            remove_updater_polkit_rule(allowed["rule"])
        if not stopped or any(allowed[key] is not None for key in ("initial", "managed", "updater")):
            try:
                subprocess.run([str(systemctl), "daemon-reload"],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=45, env=dict(ENV))
            except (OSError, subprocess.SubprocessError):
                pass
    elif allowed["rule"] is not None:
        stopped = False
        print("回滚警告：缺少 systemctl，无法核对服务状态；保留规则与安装目录。", file=sys.stderr)
    if stopped and update_slot:
        for path in (UPDATER_CODE.parent, UPDATER_ROOT, UPDATER_PRIVATE, UPDATE_CONFIG):
            quarantine_incomplete(path)
    if stopped and base_created:
        quarantine_incomplete(base)


def install(args):
    validate_install(args)
    stable = getattr(args, "github_stable", False)
    candidate = getattr(args, "github_candidate", None)
    native = native_mode(args)
    intranet = args.mode == "intranet-http"
    if args.check:
        with install_workdir() as tmp:
            if native:
                check_stable_inputs(args)
                prepare_verifiers(args, tmp, persistent=False)
                material = Preflight()
                add_stable_checks(material, args)
                material.require_ready()
            print("正在校验首装签名、版本与安装文件…", flush=True)
            if stable:
                acquire_stable(args, tmp)
            elif candidate is not None:
                acquire_candidate(args, tmp)
            else:
                acquire_snapshot(args, tmp) if intranet else acquire(args, tmp)
            if intranet:
                print("固定源码快照、前端和依赖文件已验签；未安装、未启动，也未验证内网入口。")
            else:
                print("私有候选验签与解包通过，未安装或启动；未验证依赖、Magpie 或外网。")
            return
    require(os.geteuid() == 0,
            "正式安装请使用 sudo/root 启动；安装器会完成系统准备后永久降权，应用和数据库始终以专用非 root 账号运行。")
    check_platform()
    plan = plan_host(args)
    plan.require_no_blockers()
    root = physical(args.root)
    require(not root.exists() and not root.is_symlink(), "目标目录已存在，不能覆盖或重装。")
    if getattr(args, "python", None) is not None or getattr(args, "python_sha256", None) is not None:
        approved_python(args.python, args.python_sha256)
    if getattr(args, "pg_bin", None) is not None:
        check_postgres(args)
    with install_workdir() as tmp:
        ensure_ca_store(provisioning=True)
        managed_verifiers = prepare_verifiers(args, tmp, persistent=False) if native else False
        print("正在校验首装签名、版本与安装文件…", flush=True)
        if stable:
            metadata = acquire_stable(args, tmp)
        elif candidate is not None:
            metadata = acquire_candidate(args, tmp)
        else:
            metadata = acquire_snapshot(args, tmp) if intranet else acquire(args, tmp)
        check_wheels(tmp / "app")
        stage_external_magpie(args, tmp)
        update_slot = uses_update_slot(args)
        evidence = {}
        if update_slot:
            evidence = {name: (tmp / name).read_bytes() for name in ("manifest.json", INDEX, BUNDLE)}
            require(bool(evidence["manifest.json"]), "首装清单为空。")
        ensure_support_packages(openssl_required=not native, update_manager=update_slot)
        python = ensure_python(args, provisioning=True)
        if getattr(args, "pg_bin", None) is None:
            args.pg_bin = provision_postgres(python)
        managed_python = None
        if update_slot:
            managed_python = installed_python() or provision_python()
        if managed_verifiers and update_slot:
            persist_verifiers(args)
        service, _, updater = prepare_service_accounts(args)
        service_group = _group_or_none(SERVICE_ACCOUNT)
        require(service_group is not None and service_group.gr_gid == service.pw_gid,
                "无法核对 Pivot 隔离服务组。")
        base = args.root
        prepare_install_root(args, service.pw_uid, service.pw_gid)
        base_created = getattr(args, "_prepared_root", False)
        try:
            ensure_bootstrap_guard()
            if update_slot:
                require(updater is not None and managed_python is not None,
                        "受控更新所需专用身份或固定 Python 尚未准备。")
                install_updater_code(tmp / "app")
                provision_updater_runtime(managed_python, tmp / "app/wheelhouse")
            chown_tree(tmp, service.pw_uid, service.pw_gid)
            pin = run_service_install(args, tmp, metadata, python, service)
            guard_python = (Path(managed_python["source"]) if update_slot
                            else Path(python["source"]))
            initial_unit = service_unit(
                base, service.pw_uid, service.pw_gid, pin, guard_python=guard_python).encode("ascii")
            args._initial_unit = initial_unit
            install_system_service(
                base, service.pw_uid, service.pw_gid, pin, guard_python=guard_python)
            update_result = None
            if update_slot:
                update_result = attach_update_slot(
                    args, base, service, service_group, updater, pin, evidence)
        except BaseException:
            _rollback_failed_install(
                args, base, base_created=base_created, update_slot=update_slot)
            raise
        finally:
            receipt = getattr(args, "_polkit_rule", None)
            if receipt is not None:
                receipt.pin.close()
                args._polkit_rule = None
    print(f"[PASS] Pivot {args.version} 已安装并启动；commit {metadata['build_id']}，tree {metadata['build_tree']}。")
    print(f"[PASS] 安装根：{base}；运行账号：{SERVICE_ACCOUNT} (UID {service.pw_uid}, GID {service.pw_gid})。")
    print("[PASS] systemd 单元 pivot2-v1.service 已启用并启动，首次数据库与实例初始化完成，本机 ready 探针通过。")
    if update_result is not None:
        print(f"[PASS] 同版本受控更新槽已绑定：{UPDATER_ROOT}；控制器 {UPDATER_ACCOUNT} "
              f"(UID {updater.pw_uid})，配置 SHA-256 {update_result['profile_sha256']}。")
        print("[PASS] 只读数据库描述、受保护控制器代码/运行时、更新服务与最小 Polkit 启停规则已就绪。")
    if intranet:
        from shlex import quote
        print(f"[PASS] 内网入口目标：{args.origin.rstrip('/')}/pivot2/（外部 Nginx、DNS、认证隔离未改动，入口仍关闭）。")
        print("请主人在服务器终端运行下列命令获取首次确认码，勿把结果写入交付记录。")
        print(f"sudo -u {SERVICE_ACCOUNT} {quote(str(base / 'runtime/bin/python'))} -I -B "
              f"{quote(str(base / 'app/pivot_cloud/access.py'))} code --state {quote(str(base / 'state'))}")
    else:
        print("[PASS] 服务已仅按所批模式启动；未修改外部入口。")


def main():
    if sys.argv[1:2] == ["--service"]:
        try:
            require(len(sys.argv) == 5 or len(sys.argv) == 8 and sys.argv[5] == "--web-update", "启动参数无效。")
            managed = sys.argv[6:] or None
            activate(Path(sys.argv[2]), sys.argv[3], sys.argv[4], managed=managed)
        except (Blocked, OSError, ValueError, TypeError, KeyError):
            print("拒绝启动：服务引导器、运行时校验或权限异常。", file=sys.stderr)
            return 2
    parser = argparse.ArgumentParser(description="Pivot V1 · Linux 首次安装（不修改公司入口）", allow_abbrev=False)
    parser.add_argument("--mode", choices=("intranet-http", "cloud", "local"), required=True,
                        help="intranet-http=已批准主人专用受保护内网；cloud=HTTPS；local=仅同机浏览器。")
    parser.add_argument("--origin")
    parser.add_argument("--version", required=True)
    parser.add_argument("--key", type=Path)
    parser.add_argument("--key-sha256")
    parser.add_argument("--gh", type=Path)
    parser.add_argument("--gh-sha256")
    parser.add_argument("--trusted-root", type=Path)
    parser.add_argument("--trusted-root-sha256")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--source")
    source.add_argument("--offline", type=Path)
    source.add_argument("--snapshot", type=Path)
    source.add_argument("--github-stable", action="store_true", help="仅原仓已发布的不可变正式版签名首装快照。")
    source.add_argument("--github-candidate", type=Path,
                        help="仅隔离验收：核验原仓受保护标签构建的候选制品；不登记正式更新槽。")
    parser.add_argument("--candidate-run-id", type=int, help="隔离候选独立批准的首次 Actions 运行编号。")
    parser.add_argument("--build-commit")
    parser.add_argument("--build-tree")
    parser.add_argument("--bootstrap-sha256")
    parser.add_argument("--ingress-uid", type=int)
    parser.add_argument("--native-magpie-path", choices=("/magpie/",),
                        help="仅 intranet-http：允许 Pivot 原生内嵌同源 /magpie/ 官方工作台。")
    parser.add_argument("--feedback-repository", default="",
                        help="可选 GitHub owner/repo；仅非空时启用私有 Issue 反馈发布，不接收令牌。")
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--python", type=Path)
    parser.add_argument("--python-sha256")
    parser.add_argument("--pg-bin", type=Path,
                        help="可选的外部 PostgreSQL 16 bin；默认下载锁定的 pgserver，不改产品运行时。")
    parser.add_argument("--magpie", type=Path)
    parser.add_argument("--port", type=int, default=18771)
    parser.add_argument("--check", action="store_true", help="只核验发行证据、文件与依赖锁，不运行载荷。")
    parser.add_argument("--check-host", action="store_true",
                        help="只读检查主机，列出 PASS、安装阶段自动补齐的 PLAN 和硬阻塞 BLOCKED。")
    args = parser.parse_args()
    os.umask(0o077)
    if args.check and args.check_host:
        parser.error("--check 与 --check-host 不能同时使用。")
    if args.check_host:
        report = plan_host(args)
        report.show()
        if report.blocked:
            print(f"主机预检未通过：{report.blocked} 项 BLOCKED。未下载、未创建安装根、未启动服务。", file=sys.stderr)
            return 2
        planned = sum(status == "PLAN" for status, _, _ in report.rows)
        if planned:
            print(f"没有硬阻塞；{planned} 项 PLAN 会在正式安装时自动完成。未下载、未创建安装根、未启动服务。")
        else:
            print("主机条件均已就绪。未下载或核验发行证据，也未创建安装根；发行证明与依赖锁仍须用 --check 核验。")
        return 0
    if not (args.source or args.offline or args.snapshot or args.github_stable
            or args.github_candidate is not None):
        parser.error("安装时须指定 --source、--offline、--snapshot 或 --github-stable。")
    try:
        install(args)
    except Blocked as exc:
        print(f"未启动：{exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        item = Path(exc.filename).name if exc.filename else "文件"
        print(f"未启动：缺少 {item}，请核对已授权的制品来源或本机依赖。", file=sys.stderr)
        return 2
    except (OSError, EOFError, ValueError, TypeError, KeyError, IndexError, RecursionError, AttributeError, OverflowError,
            tarfile.TarError, tarfile.HeaderError, zlib.error, http.client.HTTPException, subprocess.SubprocessError) as exc:
        print(f"未启动：下载、制品或本地环境异常（{type(exc).__name__}）；未改动接入网关。", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
