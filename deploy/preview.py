"""Private, single-user Linux preview. No service or system configuration changes."""
from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import fcntl
import getpass
import hashlib
import json
import os
from pathlib import Path
import platform
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time
import tomllib

ROOT = Path(__file__).absolute().parents[1]
HOST = "127.0.0.1"
STATE = ROOT / "private-data"
MAGPIE = ROOT / "bin" / "magpie"
RUNTIME = STATE / "runtime"


class Blocked(Exception):
    pass


def check(ok, why):
    if not ok:
        raise Blocked(why)


def check_tree(path):
    """Never traverse a link. Run before logs, credentials, probes, pip or services."""
    st = path.lstat()
    if stat.S_ISDIR(st.st_mode):
        for child in path.iterdir():
            check_tree(child)
    elif not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise Blocked("数据或运行文件包含链接、套接字或特殊文件。请先核对：" + str(path))


def preflight(state):
    for part in (*reversed(state.parents), state):
        check(not part.is_symlink(), "启动路径不能使用符号链接。")
    if state.exists():
        st = state.stat()
        check(stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077,
              "数据目录必须归本用户所有，权限为 0700。")
        check_tree(state)


def private_write(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_EXCL | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as file:
        file.write(value + "\n")


def secret(path):
    check(path.stat().st_uid == os.getuid() and stat.S_IMODE(path.stat().st_mode) == 0o600,
          "凭据必须归当前用户所有且权限为 0600。")
    value = path.read_text().strip()
    check(len(value) >= 32 and value.isascii() and all(c.isalnum() or c in "-_" for c in value),
          "凭据损坏，请恢复原始数据。")
    return value


@dataclass(frozen=True)
class Ports:
    web: int

    def __post_init__(self):
        check(10000 <= self.web <= 65532, "请选择 10000–65532 之间的起始端口。")

    @property
    def postgres(self):
        return self.web + 1

    @property
    def gateway(self):
        return self.web + 2

    @property
    def console(self):
        return self.web + 3


def bind(port):
    sock = socket.socket()
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((HOST, port))
        sock.listen()
    except OSError:
        sock.close()
        raise Blocked(f"端口 {port} 已占用。请先确认是否已启动；不会停止其他进程。")
    return sock


def runtime():
    """Use the package's own interpreter, also inherited by the managed Worker."""
    python = RUNTIME / "bin/python"
    stamp = RUNTIME / ".ready"
    if not stamp.exists():
        print("首次启动：安装 Python 依赖…", flush=True)
        subprocess.run([sys.executable, "-I", "-m", "venv", "--copies", str(RUNTIME)], check=True)
        alias = RUNTIME / "lib64"
        if alias.is_symlink() and os.readlink(alias) == "lib":  # standard Linux venv alias
            alias.unlink()
        deps = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["dependencies"]
        subprocess.run([str(python), "-I", "-m", "pip", "--isolated", "install", "--disable-pip-version-check",
                        "--quiet", "--only-binary=:all:", *deps], check=True)
        private_write(stamp, "3.12")
    if Path(sys.prefix) != RUNTIME:
        os.execv(str(python), [str(python), "-I", "-B", str(Path(__file__).absolute()), *sys.argv[1:]])


def verify_existing(ports):
    if (STATE / "settings.json").exists():
        configure(ports)
        check((STATE / "postgres/PG_VERSION").is_file() and (STATE / "cluster-id").is_file()
              and (STATE / "gateway-installed").is_file() and (STATE / "home").is_dir(),
              "原数据不完整，不会重新创建数据库或身份。请核对并恢复原安装目录。")
    elif STATE.exists():
        check(set(p.name for p in STATE.iterdir()) <= {"runtime", ".lock"},
              "缺少原有配置，不会创建空库。")


def configure(ports):
    """Use a unique, owner-chosen browser password. Store its salted hash only."""
    manifest = STATE / "settings.json"
    if not manifest.exists():
        check(sys.stdin.isatty(), "首次启动时请在交互式终端设置登录密码。")
        password = getpass.getpass("创建 Pivot 登录密码（至少 12 位）：")
        check(12 <= len(password) <= 256 and password == getpass.getpass("再次输入："),
              "请检查密码长度及两次输入。")
        salt = secrets.token_bytes(16)
        for name in ("postgres.key", "gateway.key", "console.key", "owner.key"):
            private_write(STATE / name, secrets.token_urlsafe(32))
        private_write(manifest, json.dumps({"port": ports.web, "salt": salt.hex(),
                                           "hash": derive(password, salt)}))
    for key in ("postgres.key", "gateway.key", "console.key", "owner.key"):
        secret(STATE / key)
    cfg = json.loads(manifest.read_text())
    check(cfg["port"] == ports.web, "端口与原配置不一致，未修改原数据。")
    return cfg


def derive(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600000).hex()


def pg_bin():
    path = shutil.which("postgres")
    if not path:
        path = "/usr/lib/postgresql/16/bin/postgres"
    folder = Path(path).absolute().parent
    check(all(os.access(folder / name, os.X_OK) for name in ("postgres", "initdb")),
          "请先安装 PostgreSQL 16，并把其 bin 目录加入 PATH。")
    return folder


def child_env(home):
    return {"HOME": str(home), "PATH": os.environ["PATH"], "LANG": "C.UTF-8",
            "XDG_CONFIG_HOME": str(home / ".config"), "XDG_DATA_HOME": str(home / ".local/share"),
            "XDG_CACHE_HOME": str(home / ".cache"), "XDG_RUNTIME_DIR": str(home / ".run")}


def owned(pid, ports):
    """Require all advertised listeners to belong to this child on 127.0.0.1."""
    try:
        links = {os.readlink(fd) for fd in Path(f"/proc/{pid}/fd").iterdir()}
        rows = [line.split() for line in Path("/proc/net/tcp").read_text().splitlines()[1:]]
        return all(any(row[1] == f"0100007F:{port:04X}" and row[3] == "0A"
                       and f"socket:[{row[9]}]" in links for row in rows) for port in ports)
    except OSError:
        return False


@contextmanager
def service(name, args, env, ports, wait=30):
    with ExitStack() as logging:
        # The locked upstream Magpie build prints its Web Key at startup.
        output = subprocess.DEVNULL
        if name == "postgres":
            log = STATE / "logs/postgres.log"
            fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
            output = logging.enter_context(os.fdopen(fd, "ab"))
        proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                                env=env, start_new_session=True)
    try:
        end = time.monotonic() + wait
        while proc.poll() is None and time.monotonic() < end:
            if owned(proc.pid, ports):
                yield proc
                return
            time.sleep(.1)
        detail = "请查看 private-data/logs/postgres.log。" if name == "postgres" else "请检查体验包及本机端口。"
        raise Blocked(f"{name} 启动失败，{detail}")
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT if name == "postgres" else signal.SIGTERM)
        proc.wait(timeout=25)


def start_pg(stack, ports, folder, env, *, existing_schema=None):
    import psycopg
    from alembic import command
    from alembic.config import Config

    pg = STATE / "postgres"
    stamp = STATE / "cluster-id"
    if existing_schema is None and not pg.exists() and not stamp.exists():
        subprocess.run([folder / "initdb", "-D", pg, "--username=pivot", "--auth=scram-sha-256",
                        "--no-locale", "--encoding=UTF8", f"--pwfile={STATE / 'postgres.key'}"],
                       env=env, check=True, stdout=subprocess.DEVNULL)
        private_write(stamp, str(pg.stat().st_ino))
    check(pg.exists() and stamp.exists() and str(pg.stat().st_ino) == stamp.read_text().strip()
          and (pg / "PG_VERSION").read_text().strip() == "16", "PostgreSQL 数据目录与记录不一致。")
    process = stack.enter_context(service("postgres", [folder / "postgres", "-D", pg, "-h", HOST,
                                                       "-p", str(ports.postgres), "-c", "unix_socket_directories="],
                                          env, [ports.postgres]))
    dsn = f"postgresql://pivot:{secret(STATE / 'postgres.key')}@{HOST}:{ports.postgres}/postgres"
    for _ in range(100):
        check(process.poll() is None, "PostgreSQL 意外停止。")
        try:
            with psycopg.connect(dsn, connect_timeout=2) as connection:
                actual = connection.execute("SHOW data_directory").fetchone()[0]
                check(Path(actual) == pg, "数据库身份不符，停止迁移。")
                if existing_schema is not None:
                    check(connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]
                          == existing_schema, "升级期间不自动迁移数据库。")
            break
        except psycopg.OperationalError:
            time.sleep(.1)
    else:
        raise Blocked("无法验证本次启动的 PostgreSQL。")
    config = Config(str(ROOT / "alembic.ini"))
    url = dsn.replace("postgresql://", "postgresql+psycopg://")
    config.set_main_option("sqlalchemy.url", url)
    if existing_schema is None:
        command.upgrade(config, "head")
    return url, process


def start_magpie(stack, ports, env, *, provision=True):
    import httpx

    gateway = f"http://{HOST}:{ports.gateway}"
    backend = f"http://{HOST}:{ports.console}"
    launch = {**env, "MAGPIE_ADDR": f"{HOST}:{ports.gateway}", "MAGPIE_WEB_KEY": secret(STATE / "console.key"),
              "MAGPIE_WEB_URL": f"http://{HOST}:{ports.web}/magpie/"}
    proc = stack.enter_context(service("magpie", [MAGPIE, "serve", f"--web={HOST}:{ports.console}"],
                                       launch, [ports.gateway, ports.console]))
    token = secret(STATE / "gateway.key")
    with httpx.Client(trust_env=False, timeout=5) as client:
        check(client.get(backend + "/api/state").status_code == 401, "Magpie 管理页匿名访问未被拒绝。")
        marker = STATE / "gateway-installed"
        if not marker.exists():
            check(provision, '升级不能重建原 Magpie 登录或网关配置。')
            subprocess.run([MAGPIE, "gateway-key", "add", "pivot2-preview", "--key", "-"], input=token + "\n",
                           env=launch, text=True, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=15)
            private_write(marker, "1")
        response = client.get(gateway + "/v1/models", headers={"Authorization": "Bearer " + token})
        check(response.status_code == 200, "Magpie 专属网关验证失败。")
    return gateway, backend, proc


def run(ports):
    check(sys.platform == "linux" and platform.machine() == "x86_64" and os.geteuid() != 0,
          "仅支持普通用户的 Linux x86_64。")
    check(sys.version_info[:2] == (3, 12), "请使用 Python 3.12。")
    os.umask(0o077)
    preflight(STATE)
    check(not (ROOT / "deploy").is_symlink() and not (ROOT / "deploy/magpie-release.lock").is_symlink(),
          "发布锁路径不能使用软链接。")
    check(not MAGPIE.is_symlink() and not MAGPIE.parent.is_symlink() and MAGPIE.is_file()
          and (ROOT / "frontend/dist/index.html").is_file(), "请使用完整的 Linux 体验包。")
    lock = json.loads((ROOT / "deploy/magpie-release.lock").read_text())
    with MAGPIE.open("rb") as src:
        check(hashlib.file_digest(src, "sha256").hexdigest() == lock["assets"]["linux-x86_64"]["sha256"],
              "官方 Magpie 校验不符。")
    verify_existing(ports)
    pg = pg_bin()
    with bind(ports.web) as sock, ExitStack() as stack:
        for port in (ports.postgres, ports.gateway, ports.console):
            with bind(port):
                pass
        STATE.mkdir(mode=0o700, exist_ok=True)
        guard = stack.enter_context((STATE / ".lock").open("a"))
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        home = STATE / "home"
        env = child_env(home)
        version = subprocess.check_output([pg / "postgres", "--version"], env=env, text=True)
        check(" 16." in version, "请使用 PostgreSQL 16。")
        runtime()
        config = configure(ports)
        sys.path.insert(0, str(ROOT / "deploy"))
        os.chdir(ROOT)
        sys.path.insert(0, str(ROOT))
        for directory in (home, home / ".run", STATE / "logs"):
            directory.mkdir(mode=0o700, exist_ok=True)
        os.environ.clear()
        os.environ.update(env)
        database, pg_process = start_pg(stack, ports, pg, env)
        gateway, backend, magpie_process = start_magpie(stack, ports, env)
        import preview_web
        preview_web.serve(sock, ports.web, database, gateway, backend, STATE, ROOT, config, derive,
                          pg_process, magpie_process)


def main():
    parser = argparse.ArgumentParser(description="启动私有 Pivot Linux 体验版")
    parser.add_argument("--port", type=int, default=18771)
    try:
        signal.signal(signal.SIGTERM, signal.default_int_handler)
        run(Ports(parser.parse_args().port))
    except KeyboardInterrupt:
        pass
    except Blocked as exc:
        sys.exit(str(exc))
    except Exception as exc:
        sys.exit(f"启动失败（{type(exc).__name__}），未接管其他进程。请检查本机依赖和私有日志。")


if __name__ == "__main__":
    main()
