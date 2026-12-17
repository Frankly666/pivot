"""Private V1 first install. Run ONLY after independent bootstrap SHA verification, with python3 -I -B."""
import argparse
import base64
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import http.client
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import platform
import pwd
import re
import socket
import ssl
import stat
import subprocess
import sys
import tarfile
import tempfile
import zlib
from urllib.parse import urlsplit

MIB = 1024 * 1024
SHA = r"[0-9a-f]{64}"
VERSION = r"(?:0|[1-9]\d{0,8})(?:\.(?:0|[1-9]\d{0,8})){2}"
MAGPIE = "https://usemagpie.ai/files/v0.1.5565/magpie-cli-linux-amd64"
MAGPIE_SHA = "a934c87fe4b876a6736f68bf1ef047a81391693b81e6965f1c9fae09c4bf504c"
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
migrations/versions/0002_jobs_available_at.py migrations/versions/0003_scopes.py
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


def require(condition, message):
    if not condition:
        raise Blocked(message)


def matches(pattern, value):
    return type(value) is str and bool(re.fullmatch(pattern, value, re.ASCII))


def number(value, limit, minimum=1):
    return type(value) is int and minimum <= value <= limit


def sha(data):
    return hashlib.sha256(data).hexdigest()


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


def write_verified(stream, target, length, expected):
    h = hashlib.sha256()
    with target.open("xb") as out:
        while length:
            chunk = stream.read(min(length, MIB))
            require(chunk, "制品没有下载完整。")
            length -= len(chunk)
            out.write(chunk)
            h.update(chunk)
        require(not stream.read(1) and h.hexdigest() == expected, "制品长度或 SHA-256 不符。")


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
    command = ["/usr/bin/openssl", "pkeyutl", "-verify", "-pubin", "-keyform", "DER",
               "-inkey", "key.der", "-rawin", "-in", "manifest.json", "-sigfile", "manifest.sig"]
    require(subprocess.run(command, cwd=tmp, env=ENV, capture_output=True, timeout=10).returncode == 0,
            "首装清单验签失败。")


def inspect(raw, version, now, *, snapshot=None):
    data = json.loads(raw)
    source = snapshot is not None
    require(isinstance(data, dict) and set(data) == (SOURCE_FIELDS if source else FIELDS)
            and json.dumps(data, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode() == raw,
            "不是规范的首装清单。")
    purpose, channel = ("pivot-intranet-source-v1", "internal-candidate") if source else (
        "pivot-first-install", "private-rc")
    require(data["purpose"] == purpose and data["channel"] == channel
            and number(data["v"], 1) and number(data["sequence"], 2**53 - 1)
            and data["os"] == "linux" and data["arch"] == "x86_64"
            and matches(VERSION, version) and data["version"] == version
            and all(matches(r"[0-9a-f]{40}", data[k]) for k in ("build_id", "build_tree")),
            "非当前私有候选、系统、版本或构建。")
    if source:
        require(data["mode"] == "intranet-http"
                and data["build_id"] == snapshot.build_commit and data["build_tree"] == snapshot.build_tree
                and data["bootstrap_sha256"] == snapshot.bootstrap_sha256,
                "快照模式、构建提交、Git tree 或独立引导器摘要与批准记录不符。")
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    start, end = [datetime.strptime(data[k], fmt).replace(tzinfo=timezone.utc)
                  for k in ("published_at", "expires_at")]
    require(start <= now < end <= start + timedelta(days=30), "清单已过期或本机时间不正确。")
    bootstrap = Path(__file__).read_bytes()
    require(number(data["bootstrap_size"], MIB) and len(bootstrap) == data["bootstrap_size"]
            and sha(bootstrap) == data["bootstrap_sha256"], "引导器版本不匹配。")
    require(data["magpie_url"] == MAGPIE and data["magpie_sha256"] == MAGPIE_SHA
            and data["magpie_size"] == 98754722 and type(data["magpie_size"]) is int,
            "Magpie 不是已锁定的官方版本。")
    files, sizes = data["files"], data["file_sizes"]
    required = SOURCE_REQUIRED if source else REQUIRED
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
        while chunk := gz.read(MIB):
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
            while chunk := buf.read(MIB):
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
    require(not key.is_relative_to(source), "发布公钥必须从独立已批准渠道取得，不可位于待验证快照内。")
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
    validate_magpie_lock(app)
    entry = FrontendEntries()
    with (app / "frontend/dist/index.html").open(encoding="utf-8") as page:
        entry.feed(page.read(MIB + 1))
    require(entry.scripts and all(matches(r"/pivot2/assets/[A-Za-z0-9._/-]+[.]js", name)
                                  and "frontend/dist/" + name.removeprefix("/pivot2/") in metadata["files"]
                                  for name in entry.scripts),
            "缺少同一构建已签的前端入口，不启动占位网页。")
    check_wheels(app)
    return metadata


def magpie(args, app, size):
    # Never silently follow GitHub/CDN redirects, switch mirrors, or network-fetch in offline mode.
    require(args.magpie or not (args.offline or getattr(args, "snapshot", None)),
            "须提供从批准来源独立取得的官方 Magpie 文件 (--magpie)，不自动联网。")
    url = urlsplit(MAGPIE)
    binary = app / "bin/magpie"
    binary.parent.mkdir(mode=0o700)
    with (local_file(args.magpie) if args.magpie else fetch("https://" + url.netloc, url.path)) as stream:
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
            require(info.st_uid in owners and not info.st_mode & 0o022,
                    "运行路径的所有者不可信或对其他账号可写。")
        require(stat.S_ISREG(info.st_mode) and not info.st_mode & 0o6000
                and info.st_nlink == 1 and 0 < info.st_size <= maximum, "运行文件不是独立受保护的普通文件。")
        with os.fdopen(os.dup(fd), "rb") as src:
            digest = hashlib.file_digest(src, "sha256").hexdigest()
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
    probe = ("import json,sys,venv,ensurepip; "
             "print(json.dumps([list(sys.version_info[:2]),sys.executable,sys.prefix,sys.base_prefix]))")
    with regular(path) as (fd, binary):
        require(binary["sha256"] == expected, "Python 3.12 与批准的 SHA-256 不符。")
        outcome = invoke(fd, path, ["-c", probe], env=ENV, capture_output=True, timeout=15)
    require(outcome.returncode == 0, "需要完整可信的 Python 3.12、venv 和 pip。")
    version, exe, prefix, base_prefix = json.loads(outcome.stdout)
    require(version == [3, 12] and exe == str(path) and prefix == base_prefix == str(path.parent.parent),
            "需要原生 Python 3.12；拒绝其他版本、转发器或嵌套环境。")
    return {"source": str(path), "base_prefix": base_prefix, "base": binary}


def runtime_seal(base, source):
    target = base / "runtime"
    with regular(target / "bin/python") as (_, binary), regular(target / "pyvenv.cfg", maximum=65536) as (fd, cfg):
        require(binary["sha256"] == source["base"]["sha256"], "私有解释器与批准的基础解释器不一致。")
        rows = [line.split(" = ", 1) for line in os.read(fd, cfg["size"]).decode().splitlines()]
        settings = dict(rows)
        require(len(settings) == len(rows) and settings.get("home") == str(Path(source["source"]).parent)
                and settings.get("include-system-site-packages") == "false"
                and settings.get("executable") == source["source"], "venv 基础路径或系统包隔离不匹配。")
    return dict(source, binary=binary, cfg=cfg, bootstrap=sha(Path(__file__).read_bytes()))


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


def activate(base, pin, action, *, provisioning=False, managed=None):
    require(os.geteuid() != 0 and matches(SHA, pin) and os.execve in os.supports_fd, "服务身份或完整性参数错误。")
    if not provisioning:
        require(action in ("start", "ready"), "未授权的启动操作。")
        with regular(Path(__file__), admin=True, maximum=MIB) as (_, guard):
            require(guard["sha256"] == sha(Path(__file__).read_bytes()), "启动保护程序不一致。")
    with regular(base / "runtime.seal", maximum=65536) as (fd, info):
        require(info["sha256"] == pin, "服务单元与运行时绑定不一致。")
        seal = json.loads(os.read(fd, info["size"]))
    require(sha(Path(__file__).read_bytes()) == seal["bootstrap"], "请使用本次审核的启动保护程序。")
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


def check_deps(args, app):
    python = approved_python(args.python, args.python_sha256)
    pg = physical(args.pg_bin)
    for name in ("postgres", "initdb"):
        path = pg / name
        require(path.is_file() and os.access(path, os.X_OK), f"缺少 PostgreSQL 16 的 {name}，请指定 --pg-bin。")
        result = subprocess.run([path, "--version"], capture_output=True, timeout=10, env=ENV)
        require(result.returncode == 0 and result.stdout.startswith(f"{name} (PostgreSQL) 16.".encode()),
                f"需要 PostgreSQL 16 的 {name}，不会修改已有数据库。")
    check_wheels(app)
    return python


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
            actual.append(hashlib.file_digest(stream, "sha256").hexdigest())
    require(hashes and sorted(hashes) == sorted(actual), "受信依赖与锁不一致。")


def prepare_runtime(source, base, *, installation_sha256=None):
    venv = base / "runtime"
    wheels = base / "app/wheelhouse"
    env = dict(ENV, HOME=str(base), PIP_CONFIG_FILE=os.devnull)
    options = dict(cwd=base, timeout=300, env=env, capture_output=True)
    with regular(source["source"]) as (fd, verified):
        require(verified == source["base"], "基础解释器在预检后已改变。")
        made = invoke(fd, source["source"], ["-m", "venv", "--copies", venv], **options)
        require(made.returncode == 0, "创建独立 venv 失败。")
    seal = runtime_seal(base, source)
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


def check_host(args):
    if args.mode == "intranet-http":
        try:
            ingress = pwd.getpwuid(args.ingress_uid)
            allowed = os.getegid() in os.getgrouplist(ingress.pw_name, ingress.pw_gid)
        except KeyError:
            allowed = False
        require(allowed, "未发现具有本次套接字隔离组权限的受审专用接入账号。")
    if args.mode in ("cloud", "intranet-http"):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM):
                pass
        except OSError:
            raise Blocked("内网模式需要受保护的 Unix 套接字，当前主机不支持；不会改用可远程访问的 TCP。") from None
    require(Path("/run/systemd/system").is_dir(), "未检测到运行中的 systemd，不能保证退出 SSH 后常驻。")
    for port in range(args.port, args.port + 4):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.bind(("127.0.0.1", port))
        except OSError:
            raise Blocked(f"本机端口 {port} 不可用；不会停止现有服务。") from None


def install(args):
    require(sys.platform == "linux" and platform.machine() == "x86_64", "本候选仅支持 Linux x86_64。")
    require(matches(VERSION, args.version), "版本须为三段数字。")
    snapshot = getattr(args, "snapshot", None)
    intranet = args.mode == "intranet-http"
    require((args.mode != "local") == bool(args.origin),
            "内网模式必须指定受审公司域名；本机模式不可使用域名。")
    require(intranet == bool(snapshot), "公司内网 HTTP 只允许经独立验签的固定源快照。")
    supplied = [getattr(args, k, None) for k in ("build_commit", "build_tree", "bootstrap_sha256", "ingress_uid")]
    if intranet:
        require(all(matches(r"[0-9a-f]{40}", item) for item in supplied[:2])
                and matches(SHA, supplied[2]) and supplied[2] == sha(Path(__file__).read_bytes())
                and number(supplied[3], 2**31 - 1) and supplied[3] != os.geteuid(),
                "缺少独立批准的构建/引导器摘要，或接入 UID 不是专用非零账号。")
    else:
        require(not any(v is not None for v in supplied), "当前模式不可混用内网快照参数。")
    if args.origin:
        authority(args.origin, "http" if intranet else "https")
    if args.source:
        authority(args.source)
    require(args.root.is_absolute() and 10000 <= args.port <= 65532, "请提供绝对安装路径与有效端口。")
    if not args.check:
        require(os.geteuid() != 0, "请切换到独立的非 root 服务账号，不会以 root 启动或修改系统。")
        physical(args.root)
        require(os.getegid() != 0, "请使用独立的非特权服务组。")
        require(matches(r"/[A-Za-z0-9_./-]+", str(args.root)) and args.root != Path("/"),
                "安装路径仅允许字母、数字、点、短线、下划线和斜线。")
        parent = args.root.parent.stat()
        require(parent.st_uid in {0, os.getuid()} and parent.st_mode & 0o022 == 0,
                "安装目录的父目录必须受本账号独占写入保护。")
        require(not args.root.exists(), "目标目录已存在，不能覆盖或重装。请检查现有安装状态。")
    with tempfile.TemporaryDirectory(prefix=".pivot-v1-", dir=None if args.check else args.root.parent) as d:
        tmp = Path(d).resolve()
        print("正在校验首装签名、版本与安装文件…", flush=True)
        metadata = acquire_snapshot(args, tmp) if intranet else acquire(args, tmp)
        if args.check:
            if intranet:
                print("固定源码快照、前端和依赖文件已验签；未安装、未启动，也未验证内网入口。")
            else:
                print("私有候选验签与解包通过，未安装或启动；未验证依赖、Magpie 或外网。")
            return
        python = check_deps(args, tmp / "app")
        check_host(args)
        magpie(args, tmp / "app", metadata["magpie_size"])
        if not intranet:
            require(sys.stdin.isatty(), "首次需本人在独立终端设置登录密码，不要发给 AI。")
        # Use the final venv pathname: generated scripts are not relocatable.
        # Exclusively claim a new root; no upgrade, deletion or replacement of an existing installation.
        base = args.root
        base.mkdir(mode=0o700)
        try:
            (tmp / "app").rename(base / "app")
            record = {"mode": args.mode, "origin": args.origin, "version": args.version,
                      "port": args.port, "pg_bin": str(args.pg_bin), "build": metadata["build_id"],
                      "tree": metadata["build_tree"], "sequence": metadata["sequence"]}
            if intranet:
                record.update(ingress_uid=args.ingress_uid, manifest_sha256=sha((tmp / "manifest.json").read_bytes()))
                encoded = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
                (base / "installation.json").write_bytes(encoded)
                pin = prepare_runtime(python, base, installation_sha256=sha(encoded))
            else:
                pin = prepare_runtime(python, base)
                record["archive"] = metadata["archive_sha256"]
                (base / "installation.json").write_text(json.dumps(record))
            for name in ("manifest.sig", "manifest.json", "key.der"):
                (tmp / name).rename(base / name)
            activate(base, pin, "provision", provisioning=True)
        except BaseException:
            # No service is started by provision. Quarantine only this newly created directory.
            failed = base.with_name(base.name + ".incomplete-" + os.urandom(6).hex())
            base.rename(failed)
            print(f"本次未完成的安装已隔离至 {failed}，没有修改已有站点。", file=sys.stderr)
            raise
    status = "本机文件与独立实例状态已准备" if intranet else "本机文件与登录凭据已准备"
    print(f"{status}。尚未启动服务或验证内网入口，不会更改现有网关。请审核 {base}/pivot2-v1.service。")


def main():
    if sys.argv[1:2] == ["--service"]:
        try:
            require(len(sys.argv) == 5 or len(sys.argv) == 8 and sys.argv[5] == "--web-update", "启动参数无效。")
            managed = sys.argv[6:] or None
            activate(Path(sys.argv[2]), sys.argv[3], sys.argv[4], managed=managed)
        except (Blocked, OSError, ValueError, TypeError, KeyError):
            print("拒绝启动：服务引导器、运行时校验或权限异常。", file=sys.stderr)
            return 2
    parser = argparse.ArgumentParser(description="Pivot V1 · Linux 私有候选首次安装（不修改公司入口）")
    parser.add_argument("--mode", choices=("intranet-http", "cloud", "local"), required=True,
                        help="intranet-http=已批准主人专用受保护内网；cloud=HTTPS；local=仅同机浏览器。")
    parser.add_argument("--origin")
    parser.add_argument("--version", required=True)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--key-sha256", required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--source")
    source.add_argument("--offline", type=Path)
    source.add_argument("--snapshot", type=Path)
    parser.add_argument("--build-commit")
    parser.add_argument("--build-tree")
    parser.add_argument("--bootstrap-sha256")
    parser.add_argument("--ingress-uid", type=int)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--python", type=Path)
    parser.add_argument("--python-sha256")
    parser.add_argument("--pg-bin", type=Path, default=Path("/usr/lib/postgresql/16/bin"))
    parser.add_argument("--magpie", type=Path)
    parser.add_argument("--port", type=int, default=18771)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        install(args)
    except Blocked as exc:
        print(f"未启动：{exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        item = Path(exc.filename).name if exc.filename else "文件"
        print(f"未启动：缺少 {item}，请核对已授权的制品来源或本机依赖。", file=sys.stderr)
        return 2
    except (OSError, EOFError, ValueError, TypeError, KeyError, IndexError, RecursionError,
            tarfile.TarError, zlib.error, http.client.HTTPException, subprocess.SubprocessError) as exc:
        print(f"未启动：下载、制品或本地环境异常（{type(exc).__name__}）；未改动接入网关。", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
