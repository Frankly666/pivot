"""Pivot V1 service: exclusive state, loopback only for LOCAL, owner UDS only for CLOUD."""
import contextlib
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import stat
import struct
import subprocess
import sys
import time
from urllib.parse import urlsplit

APP = Path(__file__).absolute().parents[1]
BASE = APP.parent
STATE = BASE / "state"
SOCKET = Path("/run/pivot2-v1/owner.sock")
FEEDBACK_REPOSITORY = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}/[A-Za-z0-9_.-]{1,100}")
# The isolated installer launches this file by path. Library imports must
# not make deploy/install.py shadow the top-level install package.
if __name__ == "__main__":
    sys.path.insert(0, str(APP))
from deploy import preview as local

check = local.check


def valid_feedback_repository(value):
    return (type(value) is str and FEEDBACK_REPOSITORY.fullmatch(value) is not None
            and value.split("/", 1)[1] not in {".", ".."})


def read_config():
    check(sys.version_info[:2] == (3, 12) and sys.platform == "linux"
          and os.getuid() > 0 and os.getgid() > 0, "请使用独立普通服务账号和 Python 3.12。")
    check(BASE.resolve() == BASE and BASE.stat().st_uid == os.getuid()
          and stat.S_IMODE(BASE.stat().st_mode) == 0o700
          and re.fullmatch(r"/[A-Za-z0-9_./-]+", str(BASE)), "安装路径或权限已改变。")
    raw = (BASE / "installation.json").read_bytes()
    cfg = json.loads(raw)
    origin = cfg["origin"]
    mode = cfg["mode"]
    if mode in ("cloud", "intranet-http"):
        http = mode == "intranet-http"
        scheme, default = ("http", 80) if http else ("https", 443)
        parsed = urlsplit(origin)
        check(origin == f"{scheme}://{parsed.netloc}" and parsed.hostname and parsed.port != default
              and re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+(?::[1-9][0-9]{0,4})?", parsed.netloc),
              "未识别的企业内网域名或传输模式。")
        if http:
            uid = cfg["ingress_uid"]
            check(type(uid) is int and 0 < uid < 2**31 and uid != os.geteuid()
                  and os.environ.get("PIVOT_REVIEWED_INSTALLATION_SHA256") == hashlib.sha256(raw).hexdigest(),
                  "缺少管理员批准的主人专用接入配置，或入站配置已改变。")
    else:
        check(cfg["mode"] == "local" and origin is None, "启动模式与来源不符。")
    if "native_magpie_path" in cfg:
        check(mode == "intranet-http" and cfg["native_magpie_path"] == "/magpie/",
              "原生 Magpie 入口只允许 intranet-http 的精确值 /magpie/。")
    if "feedback_repository" in cfg:
        repo = cfg["feedback_repository"]
        check(type(repo) is str and (not repo or valid_feedback_repository(repo)),
              "反馈仓库配置无效。")
    return cfg


def service_unit(base, uid, gid, pin, *, guard_python=None, managed=None):
    # No parameters from the URL, credentials, or shell substitutions in this file.
    check(re.fullmatch(r"[0-9a-f]{64}", pin), "缺少受审服务运行时绑定。")
    if guard_python is None:
        check(managed is None, "受控更新单元缺少受保护解释器路径。")
        guard_python = "/usr/bin/python3"
    else:
        check(isinstance(guard_python, (str, Path)), "受保护解释器路径无效。")
        guard_python = Path(guard_python)
        check(guard_python.is_absolute() and guard_python.resolve() == guard_python
              and re.fullmatch(r"/[A-Za-z0-9_./-]+", str(guard_python))
              and ".." not in guard_python.parts, "受保护解释器路径不安全。")
    run = f"{guard_python} -I -B -S /usr/local/libexec/pivot2-v1/bootstrap.py --service {base} {pin}"
    extra = ""
    if managed is not None:
        profile, expected = managed
        check(re.fullmatch(r"/[a-zA-Z0-9_./-]+", str(profile)) and ".." not in Path(profile).parts
              and re.fullmatch(r"[0-9a-f]{64}", expected), "管理员更新入口未固定。")
        extra = f" --web-update {profile} {expected}"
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

[Install]
WantedBy=multi-user.target
"""


def provision(ports, pin, mode="local"):
    check(not STATE.exists() and not STATE.is_symlink(), "已有安装状态，不会覆盖。")
    if mode != "intranet-http":
        check(sys.stdin.isatty(), "请在本人终端设置首次登录密码。")
    STATE.mkdir(mode=0o700)
    if mode == "intranet-http":
        for key in ("postgres.key", "gateway.key", "console.key", "owner.key"):
            local.private_write(STATE / key, secrets.token_urlsafe(32))
        local.private_write(STATE / "settings.json", json.dumps({"port": ports.web}))
    else:
        local.configure(ports)
    local.private_write(STATE / "instance", secrets.token_hex(16))
    local.private_write(STATE / "first-start", "pending")
    local.private_write(BASE / "pivot2-v1.service", service_unit(BASE, os.getuid(), os.getgid(), pin).rstrip())


@contextlib.contextmanager
def owner_socket(path):
    parent = path.parent.stat()
    check(path.parent.resolve() == path.parent and parent.st_uid == os.getuid()
          and parent.st_gid == os.getgid() and stat.S_IMODE(parent.st_mode) in (0o700, 0o750),
          "缺少受保护的服务运行目录。")
    # RuntimeDirectory is managed by systemd. Never unlink a pre-existing socket.
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.bind(str(path))
        ident = path.lstat().st_ino
        try:
            path.chmod(0o660)
            sock.listen()
            yield sock
        finally:
            with contextlib.suppress(FileNotFoundError):
                if path.lstat().st_ino == ident:
                    path.unlink()


class UnixConnection(http.client.HTTPConnection):
    def __init__(self, host, uds):
        super().__init__(host, timeout=2)
        self.uds = uds

    def connect(self):
        info = self.uds.lstat()
        check(stat.S_ISSOCK(info.st_mode) and info.st_uid == os.getuid()
              and stat.S_IMODE(info.st_mode) in (0o600, 0o660), "服务套接字未受保护。")
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(self.uds))
        if sys.platform == "darwin":
            # Darwin's LOCAL_PEERCRED returns xucred (version and effective UID first).
            raw = self.sock.getsockopt(0, socket.LOCAL_PEERCRED, 128)
            version, uid = struct.unpack_from("=II", raw)
            check(version == 0, "服务身份格式不受支持。")
        else:
            _, uid, _ = struct.unpack("3i", self.sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        check(uid == os.getuid(), "服务身份不一致。")


def response(connection, path):
    try:
        connection.request("GET", path, headers={"Connection": "close", "Accept-Encoding": "identity"})
        with connection.getresponse() as result:
            return result.status, result.getheader("Location"), result.read(64 * 1024)
    finally:
        connection.close()


def probe(cfg, instance, uds=SOCKET):
    intranet = cfg["mode"] == "intranet-http"
    cloud = cfg["mode"] == "cloud" or intranet

    def get(path):
        conn = (UnixConnection(urlsplit(cfg["origin"]).netloc, uds) if cloud else
                http.client.HTTPConnection("127.0.0.1", cfg["port"], timeout=2))
        return response(conn, path)

    status, _, raw = get("/api/health")
    check(status == 200, "Pivot 未就绪，不要修改代理。")
    health = json.loads(raw)
    check(isinstance(health, dict) and health.get("ok") is True, "健康响应无效。")
    if cloud:
        contract = "pivot2-intranet-http-v1" if intranet else "pivot2-cloud-v1"
        check(health == {"ok": True, "contract": contract, "version": cfg["version"],
                         "instance": instance}, "健康响应不是本次安装的 Pivot。")
        if intranet:
            for path in ("/pivot2/", "/login"):
                status, target, _ = get(path)
                check(status in (403, 404) and target is None, "本机探针不应能打开主人页面。")
            return
    else:
        check(health.get("contract") == "pivot2", "本机服务身份不符。")
    status, target, _ = get("/pivot2/")
    check(status == (303 if cloud else 307) and target == "/login", "未登录竟能进入或登录路由不正确。")
    status, _, page = get("/login")
    check(status == 200 and b"Pivot" in page and b"password" in page, "Pivot 登录页未就绪。")


def await_ready(cfg, instance, timeout=110):
    deadline = time.monotonic() + timeout
    while True:
        try:
            probe(cfg, instance)
            break
        except (OSError, http.client.HTTPException):
            check(time.monotonic() < deadline, "没有收到 Pivot 本机就绪信号；请检查本服务，勿修改代理。")
            time.sleep(.4)
    if cfg["mode"] in ("cloud", "intranet-http"):
        print("本机 Pivot 已核验；只有独立验证主人专用入口后才可交付内网地址。"
              "供应商和 Worker Agent 由本人稍后配置。")
    else:
        print(f"仅本机可访问：http://127.0.0.1:{cfg['port']}/pivot2/")


def start(cfg, ports, instance, managed=None):
    local.preflight(STATE)
    check((STATE / "settings.json").is_file(), "原有配置丢失，停止服务，不会创建空库。")
    credentials = local.configure(ports)
    intranet = cfg["mode"] == "intranet-http"
    if intranet:
        check(credentials == {"port": ports.web}, "内网实例不接受账号、登录票据或旧登录配置。")
    first = STATE / "first-start"
    if managed is not None:
        check(not first.exists(), "先完成原安装的数据初建，不能用网页升级初始化。")
    if not first.exists():
        local.verify_existing(ports)
    else:
        check(first.read_text().strip() == "pending", "首次启动标记损坏。")
    lock = json.loads((APP / "deploy/magpie-release.lock").read_bytes())
    check(not local.MAGPIE.is_symlink() and not local.MAGPIE.parent.is_symlink()
          and (APP / "frontend/dist/index.html").is_file(), "缺少受信组件。")
    with local.MAGPIE.open("rb") as stream:
        check(hashlib.file_digest(stream, "sha256").hexdigest() == lock["assets"]["linux-x86_64"]["sha256"],
              "Magpie 校验失败。")
    os.chdir(APP)
    os.environ.clear()
    os.environ["PATH"] = f"/usr/local/libexec/pivot2-v1:{BASE}/runtime/bin:/usr/bin:/bin"
    home = STATE / "home"
    env = local.child_env(home)
    os.environ.update(env)
    pg = Path(cfg["pg_bin"])
    for name in ("postgres", "initdb"):
        check(subprocess.check_output([pg / name, "--version"], env=env, timeout=10)
              .startswith(f"{name} (PostgreSQL) 16.".encode()), "数据库主版本不匹配。")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with contextlib.ExitStack() as stack:
        guard = stack.enter_context((STATE / ".lock").open("a"))
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        web = stack.enter_context(local.bind(ports.web))
        for port in (ports.postgres, ports.gateway, ports.console):
            with local.bind(port):
                pass
        cloud = cfg["mode"] == "cloud" or intranet
        if cloud:
            from deploy import cloud_web
            owner = stack.enter_context(owner_socket(SOCKET))
        else:
            from deploy import preview_web
        for directory in (home, home / ".run", STATE / "logs"):
            directory.mkdir(mode=0o700, exist_ok=True)
        if managed is not None:
            root, fence, update, profile = managed
            schema = fence.expected.schema
        else:
            root, fence, update, profile, schema = APP, None, None, None, None
        start_sibling = None
        if managed is None:
            db, pg_proc = local.start_pg(stack, ports, pg, env)
            gateway, backend, mp_proc = local.start_magpie(stack, ports, env)
        else:
            db, pg_proc = local.start_pg(stack, ports, pg, env, existing_schema=schema)
            gateway, backend = f"http://{local.HOST}:{ports.gateway}", f"http://{local.HOST}:{ports.console}"
            mp_proc = None

            def start_sibling():
                return local.start_magpie(stack, ports, env, provision=False)[2]
        if first.exists():
            first.unlink()
        if cloud:
            credentials.update(instance_id=instance, version=cfg["version"], worker_socket=web)
            feedback_repository = cfg.get("feedback_repository", "")
            credentials.update(feedback_repository=feedback_repository,
                               feedback_publish=bool(feedback_repository))
            if intranet:
                credentials.update(mode="intranet-http", ingress_uid=cfg["ingress_uid"])
                if "native_magpie_path" in cfg:
                    credentials["native_magpie_path"] = cfg["native_magpie_path"]
            cloud_web.serve(owner, cfg["origin"], db, gateway, backend, STATE, root,
                            credentials, local.derive, pg_proc, mp_proc,
                            release_control=update, release_fence=fence, release_profile=profile,
                            start_sibling=start_sibling)
        else:
            # The old foreground preview announces a URL before uvicorn has started.
            # Only ExecStartPost is allowed to report local readiness.
            with open(os.devnull, "w") as quiet, contextlib.redirect_stdout(quiet):
                preview_web.serve(web, ports.web, db, gateway, backend, STATE, APP,
                                  credentials, local.derive, pg_proc, mp_proc)


def main():
    try:
        os.umask(0o077)
        cfg = read_config()
        ports = local.Ports(cfg["port"])
        local.STATE = STATE
        if len(sys.argv) == 3 and sys.argv[1] == "provision":
            provision(ports, sys.argv[2], cfg["mode"])
            return 0
        args = sys.argv[1:]
        check(args in (["start"], ["ready"]) or len(args) == 4 and args[0] in {"start", "ready"}
              and args[1] == "--web-update", "需要 start 或 ready。")
        instance = local.secret(STATE / "instance")
        check(re.fullmatch(r"[0-9a-f]{32}", instance), "实例标识错误。")
        managed = None
        if len(args) == 4:
            require_intranet = cfg["mode"] == "intranet-http"
            check(require_intranet, "网页升级只支持已批准的内网工作台。")
            from pivot_release_update.managed import app_slot, approved_profile
            profile = approved_profile(args[2], args[3])
            check(profile.app_base == BASE and profile.public_origin == cfg["origin"]
                  and len({profile.app_uid, profile.controller_uid, cfg["ingress_uid"]}) == 3,
                  "受控升级配置、服务、控制器或入口身份与原安装不匹配。")
            root, fence, update = app_slot(profile, instance)
            cfg = {**cfg, "version": fence.expected.version}
            if args[0] == "start":
                # Only complete signed layers can shadow the immutable host code;
                # every allowed package root was checked in app_slot.
                sys.path.insert(0, str(root))
            managed = root, fence, update, profile
        if args[0] == "ready":
            await_ready(cfg, instance)
        else:
            start(cfg, ports, instance, managed)
        return 0
    except KeyboardInterrupt:
        return 0 if sys.argv[1:2] == ["start"] else 1
    except local.Blocked as exc:
        print(f"Pivot 未就绪：{exc}", file=sys.stderr)
    except Exception as exc:
        print(f"Pivot 未就绪：{type(exc).__name__}。不应开放入口。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
