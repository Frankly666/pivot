"""Install Pivot2 and one official Magpie; reuse never reads or changes provider or Web keys.

Default ports are 3425/3430. Explicit alternate ports are for isolated testing
and collision-free installations. Every listener must belong to the same PID.
Secrets are environment-file only, 0600, never arguments or normal output.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import platform
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from http.client import HTTPConnection
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
LOCK = json.loads((ROOT / "deploy/magpie-release.lock").read_text())


class InstallBlocked(RuntimeError):
    pass


@dataclass(frozen=True)
class Instance:
    binary: str
    version: str
    pid: int
    gateway: int
    web: int
    owned: bool


def run(args: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, env=env, text=True, capture_output=True, check=True)


def http_status(port: int, path: str, token: str = "") -> int:
    conn = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        headers = {"Authorization": f"Bearer {token}"} if token else {"Accept": "text/html,application/json"}
        conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        response.read()
        return response.status
    except OSError:
        return 0
    finally:
        conn.close()


def version_tuple(value: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in value.split("."))
    except ValueError as exc:
        raise InstallBlocked("无法识别 Magpie 版本。") from exc


def process_matches(pid: int, binary: Path, gateway: int, web: int) -> bool:
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode()
        owned = {os.readlink(fd)[8:-1] for fd in Path(f"/proc/{pid}/fd").iterdir() if os.readlink(fd).startswith("socket:[")}
        rows = Path("/proc/net/tcp").read_text().splitlines()[1:] + Path("/proc/net/tcp6").read_text().splitlines()[1:]
        listeners = {int(row.split()[1].split(":")[1], 16) for row in rows if row.split()[3] == "0A" and row.split()[9] in owned}
    except (OSError, ValueError, IndexError):
        return False
    return str(binary.resolve()) in cmdline and "serve" in cmdline and {gateway, web} <= listeners


def status_json(binary: Path, gateway: int) -> dict[str, object]:
    try:
        return json.loads(run([str(binary), "status", "--json", "--addr", f"127.0.0.1:{gateway}"]).stdout)
    except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        raise InstallBlocked("Magpie 状态无法识别；不会接管或重启该进程。") from exc


def discover(binary: Path, gateway: int, web: int, *, expected_pid: int | None = None) -> Instance | None:
    gateway_status, web_status = http_status(gateway, "/v1/models"), http_status(web, "/")
    if not gateway_status and not web_status:
        return None
    if not binary.is_file():
        raise InstallBlocked("端口已有服务但未找到对应 Magpie 二进制；安装已阻塞。")
    status = status_json(binary, gateway)
    pid, version = int(status.get("pid", 0)), str(status.get("version", ""))
    if not status.get("running") or not process_matches(pid, binary, gateway, web):
        raise InstallBlocked("推理网关与官方 Web 不属于同一个 Magpie 进程；安装已阻塞。")
    if expected_pid is not None and pid != expected_pid:
        raise InstallBlocked("本次安装创建的 Magpie PID 已变化；不会接管其他实例。")
    if version_tuple(version) < version_tuple(LOCK["minimum_reuse_version"]):
        raise InstallBlocked(f"Magpie {version} 低于已验证复用版本；请先按官方流程升级。")
    if web_status != 401 or http_status(web, "/api/state") != 401:
        raise InstallBlocked("官方 Web 鉴权或匿名管理路由异常；安装已阻塞。")
    return Instance(str(binary), version, pid, gateway, web, expected_pid is not None)


def download(url: str, partial: Path) -> None:
    with urlopen(url, timeout=180) as response, partial.open("wb") as out:
        shutil.copyfileobj(response, out)


def install_binary(target: Path) -> None:
    asset = LOCK["assets"].get(f"{platform.system().lower()}-{platform.machine().lower()}")
    if asset is None:
        raise InstallBlocked("此平台尚未锁定 Magpie 安装包与 SHA-256。")
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".download")
    try:
        try:
            download(asset["url"], partial)
        except HTTPError as exc:
            if exc.code != 403 or "github_url" not in asset:
                raise
            download(asset["github_url"], partial)
        if not hmac.compare_digest(hashlib.sha256(partial.read_bytes()).hexdigest(), asset["sha256"]):
            raise InstallBlocked("Magpie 安装包 SHA-256 不匹配；未安装任何文件。")
        os.chmod(partial, 0o700)
        if run([str(partial), "--version"]).stdout.strip() != f"magpie {LOCK['version']}":
            raise InstallBlocked("下载的二进制版本与锁文件不符；未安装。")
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


def private_file(path: Path) -> bool:
    """A credential file must be a regular 0600 file, never a symlink."""
    return path.is_file() and not path.is_symlink() and not path.stat().st_mode & 0o077


def write_secret(path: Path) -> str:
    if path.exists():
        if not private_file(path):
            raise InstallBlocked(f"凭据文件权限必须为 0600：{path}")
        return path.read_text().strip()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as out:
        out.write(secrets.token_urlsafe(32) + "\n")
    return path.read_text().strip()


def read_pid(runtime: Path, name: str) -> int | None:
    try:
        record = json.loads((runtime / f"{name}.pid").read_text())
        pid = int(record["pid"])
        if pid <= 1:
            return None
        os.kill(pid, 0)
        if sys.platform == "darwin":
            result = subprocess.run(["/bin/ps", "-ww", "-p", str(pid), "-o", "command="],
                                    capture_output=True, text=True)
            if result.returncode or not result.stdout.strip():
                return None
            cmdline = result.stdout
        else:
            cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode()
        if not record.get("owned") or any(str(value) not in cmdline for value in record["identity"]):
            return None
        return pid
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def spawn(runtime: Path, name: str, args: list[str], env: dict[str, str], log: str | None = None) -> int:
    existing = read_pid(runtime, name)
    if existing:
        return existing
    output = (runtime / (log or f"{name}.log")).open("a")
    os.chmod(output.name, 0o600)
    proc = subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, start_new_session=True, cwd=ROOT)
    identity = [str(env["HOME"])] if name == "magpie" else [args[0]]
    (runtime / f"{name}.pid").write_text(json.dumps({"pid": proc.pid, "owned": True, "identity": identity}))
    os.chmod(runtime / f"{name}.pid", 0o600)
    return proc.pid


def process_env(pid: int) -> dict[str, str]:
    return dict(item.split("=", 1) for item in Path(f"/proc/{pid}/environ").read_bytes().decode().split("\0") if "=" in item)


def stop(runtime: Path, name: str) -> None:
    pid = read_pid(runtime, name)
    if pid:
        pgid = os.getpgid(pid)
        if pgid == pid:
            os.killpg(pgid, signal.SIGTERM)
        else:
            os.kill(pid, signal.SIGTERM)
        for _ in range(100):
            try:
                Path(f"/proc/{pid}/cmdline").read_text()
            except OSError:
                break
            time.sleep(0.1)
        else:
            raise InstallBlocked(f"受控 {name} 进程未在停止期限内退出；不会继续启动或接管。")
        (runtime / f"{name}.pid").unlink(missing_ok=True)


def current_env_matches(pid: int, values: dict[str, str]) -> bool:
    try:
        return all(process_env(pid).get(key) == value for key, value in values.items())
    except OSError:
        return False


def render(source: Path, target: Path, values: dict[str, str | int]) -> None:
    text = source.read_text()
    for key, value in values.items():
        text = text.replace(f"@{key}@", str(value))
    if re.search(r"@[A-Z][A-Z0-9_]*@", text):
        raise InstallBlocked("Nginx 模板变量未完整替换。")
    target.write_text(text)


def env_text(values: dict[str, str]) -> str:
    for key, value in values.items():
        if not key.replace("_", "").isalnum() or not key.isupper() or "\n" in value or "\r" in value:
            raise InstallBlocked("服务环境变量包含非法名称或换行。")
    return "".join(f"{key}={value}\n" for key, value in values.items())


def reused_gateway_token(instance: Instance, runtime: Path) -> str:
    """Keep a verified credential, use a readable catalog, or create a dedicated key."""
    path = runtime / "magpie-gateway.key"
    if private_file(path):
        token = path.read_text().strip()
        if http_status(instance.gateway, "/v1/models", token) == 200:
            return token
    if http_status(instance.gateway, "/v1/models") == 200:
        return ""
    token = write_secret(path)
    registration = subprocess.run([instance.binary, "gateway-key", "add", "pivot2", "--key", "-"], input=token + "\n", text=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if registration.returncode or http_status(instance.gateway, "/v1/models", token) != 200:
        raise InstallBlocked("已有 Magpie 需要鉴权且专用推理 Key 注册失败；未修改供应商。")
    return token


def gateway_token(args: argparse.Namespace, runtime: Path, instance: Instance) -> str:
    """Explicit private file first, then the owned key, then a verified existing instance."""
    if args.model_token_file:
        if not private_file(args.model_token_file):
            raise InstallBlocked("推理凭据文件权限必须为 0600。")
        return args.model_token_file.read_text().strip()
    if instance.owned:
        return (runtime / "magpie-gateway.key").read_text().strip()
    return reused_gateway_token(instance, runtime)


def console_key_file(home: Path, runtime: Path, instance: Instance) -> str:
    if instance.owned:
        return str(runtime / "magpie-web.key")
    path = home / ".config/dsh-stack/magpie-web.key"
    return str(path) if private_file(path) else ""


def admin_token(runtime: Path) -> str:
    """Keep an existing private admin token; never ship the development default."""
    path = runtime / "pivot2.env"
    if not path.exists():
        return secrets.token_urlsafe(32)
    if not private_file(path):
        raise InstallBlocked(f"服务环境文件权限必须为 0600：{path}")
    for line in path.read_text().splitlines():
        key, _, value = line.partition("=")
        if key == "PIVOT_ADMIN_TOKEN" and value and value != "test-admin-token":
            return value
    return secrets.token_urlsafe(32)


def write_env(runtime: Path, values: dict[str, str]) -> None:
    """The service environment holds the admin token and gateway key; create it 0600."""
    path = runtime / "pivot2.env"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as out:
        out.write(env_text(values))
    os.chmod(path, 0o600)


def ensure_owned_env(home: Path, runtime: Path, instance: Instance, http_port: int) -> dict[str, str]:
    if not instance.owned:
        return {}
    values = {"MAGPIE_ADDR": f"127.0.0.1:{instance.gateway}", "MAGPIE_WEB_KEY": (runtime / "magpie-web.key").read_text().strip(), "MAGPIE_WEB_URL": f"http://127.0.0.1:{http_port}/magpie/"}
    path = runtime / "magpie.env"
    path.write_text(env_text(values))
    os.chmod(path, 0o600)
    return service_env(home, values)


def service_env(home: Path, values: dict[str, str]) -> dict[str, str]:
    path = Path(values.pop("_env_file", "")) if "_env_file" in values else None
    if path:
        values = dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)
    env = {**os.environ, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "XDG_DATA_HOME": str(home / ".local/share"), "XDG_RUNTIME_DIR": str(home / ".runtime")}
    env.update(values)
    Path(env["XDG_RUNTIME_DIR"]).mkdir(parents=True, exist_ok=True)
    return env


def boot_units(home: Path, runtime: Path, instance: Instance, http_port: int) -> bool:
    """Install only Pivot2-owned user units; use them when a user bus exists."""
    units = home / ".config/systemd/user"
    units.mkdir(parents=True, exist_ok=True)
    if instance.owned:
        (units / "pivot2-magpie.service").write_text(f"[Unit]\nDescription=Pivot2-owned official Magpie\n[Service]\nEnvironmentFile={runtime}/magpie.env\nExecStart={instance.binary} serve --web=127.0.0.1:{instance.web}\nRestart=on-failure\n[Install]\nWantedBy=default.target\n")
    names = ["pivot2-api.service", "pivot2-web.service"]
    try:
        run(["systemctl", "--user", "daemon-reload"])
    except (OSError, subprocess.CalledProcessError):
        return False
    if instance.owned:
        names.append("pivot2-magpie.service")
    run(["systemctl", "--user", "enable", *names])
    run(["systemctl", "--user", "restart", *names])
    return True


def prepare(args: argparse.Namespace) -> Instance:
    home, runtime = args.home.resolve(), args.runtime.resolve()
    runtime.mkdir(parents=True, exist_ok=True)
    os.chmod(runtime, 0o700)
    owner_path = runtime / "magpie-owner"
    if owner_path.exists():
        owner = json.loads(owner_path.read_text())
        owned_binary = Path(owner["binary"])
        expected_pid = int(owner["pid"])
        if not http_status(args.gateway_port, "/v1/models") and not http_status(args.web_port, "/"):
            ensure_owned_env(home, runtime, Instance(str(owned_binary), LOCK["version"], expected_pid, args.gateway_port, args.web_port, True), args.http_port)
            spawn(runtime, "magpie", [str(owned_binary), "serve", f"--web=127.0.0.1:{args.web_port}"], service_env(home, {"_env_file": str(runtime / "magpie.env")}))
            expected_pid = read_pid(runtime, "magpie") or 0
            for _ in range(100):
                if http_status(args.web_port, "/") == 401:
                    break
                time.sleep(0.1)
            owner["pid"] = expected_pid
            owner_path.write_text(json.dumps(owner))
        discovered = discover(owned_binary, args.gateway_port, args.web_port, expected_pid=expected_pid)
        if discovered:
            ensure_owned_env(home, runtime, Instance(**asdict(discovered) | {"owned": True}), args.http_port)
            return Instance(**asdict(discovered) | {"owned": True})
        raise InstallBlocked("本次安装的 Magpie 不在预期 PID；不会接管新进程。")
    default_binary = Path(shutil.which("magpie") or home / ".local/bin/magpie")
    binary = args.magpie_binary.resolve() if args.magpie_binary else (default_binary if default_binary.is_file() else home / ".local/bin/magpie")
    instance = discover(binary, args.gateway_port, args.web_port)
    if instance:
        return instance
    if http_status(args.gateway_port, "/v1/models") or http_status(args.web_port, "/"):
        raise InstallBlocked("目标端口被占用且无法确认 Magpie 归属。")
    if default_binary.is_file() and discover(default_binary, args.gateway_port, args.web_port):
        raise AssertionError("unreachable")
    if not binary.exists():
        install_binary(binary)
    write_secret(runtime / "magpie-web.key")
    write_secret(runtime / "magpie-gateway.key")
    values = {"MAGPIE_ADDR": f"127.0.0.1:{args.gateway_port}", "MAGPIE_WEB_KEY": (runtime / "magpie-web.key").read_text().strip(), "MAGPIE_WEB_URL": f"http://127.0.0.1:{args.http_port}/magpie/"}
    (runtime / "magpie.env").write_text(env_text(values))
    os.chmod(runtime / "magpie.env", 0o600)
    env = service_env(home, {"_env_file": str(runtime / "magpie.env")})
    spawn(runtime, "magpie", [str(binary), "serve", f"--web=127.0.0.1:{args.web_port}"], env)
    for _ in range(100):
        if http_status(args.web_port, "/") == 401:
            break
        time.sleep(0.1)
    created = discover(binary, args.gateway_port, args.web_port, expected_pid=read_pid(runtime, "magpie"))
    if not created:
        raise InstallBlocked("官方 Magpie 新装后未就绪。")
    register = subprocess.run([str(binary), "gateway-key", "add", "pivot2", "--key", "-"], env=env, input=(runtime / "magpie-gateway.key").read_text(), text=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if register.returncode:
        raise InstallBlocked("官方 Magpie 推理凭据注册失败；未输出凭据。")
    (runtime / "magpie-owner").write_text(json.dumps({"pid": created.pid, "binary": str(binary), "home": str(home)}))
    os.chmod(runtime / "magpie-owner", 0o600)
    return created


def service_values(args: argparse.Namespace, home: Path, runtime: Path, instance: Instance) -> dict[str, str]:
    return {
        "PYTHONPATH": str(ROOT), "PIVOT_HOST": "127.0.0.1", "PIVOT_PORT": str(args.api_port), "PIVOT_ADMIN_TOKEN": admin_token(runtime),
        "PIVOT_MAGPIE_URL": f"http://127.0.0.1:{instance.gateway}", "PIVOT_MAGPIE_TOKEN": gateway_token(args, runtime, instance),
        "PIVOT_MODEL_CONSOLE_MODE": "same-origin", "PIVOT_MODEL_CONSOLE_BACKEND": f"http://127.0.0.1:{instance.web}",
        "PIVOT_MODEL_CONSOLE_KEY_FILE": console_key_file(home, runtime, instance), "PIVOT_MODEL_CONSOLE_URL": "", "PIVOT_PUBLIC_ORIGIN": "",
    }


def start_services(runtime: Path, home: Path, instance: Instance, values: dict[str, str], env: dict[str, str], http_port: int) -> None:
    """Signal or start only processes this installation owns, then verify the entry."""
    if read_pid(runtime, "nginx"):
        native_pid = int((runtime / "nginx-native.pid").read_text())
        if native_pid != read_pid(runtime, "nginx"):
            raise InstallBlocked("Nginx 原生 PID 与受控记录不一致；不会发送信号。")
        os.kill(native_pid, signal.SIGHUP)
    else:
        spawn(runtime, "nginx", ["nginx", "-c", str(runtime / "nginx.conf")], os.environ.copy())
    api_pid = read_pid(runtime, "api")
    managed = boot_units(home, runtime, instance, http_port)
    if managed:
        stop(runtime, "nginx")
        stop(runtime, "api")
        api_pid = None
    elif api_pid and not current_env_matches(api_pid, values):
        stop(runtime, "api")
        api_pid = None
    if not managed and not api_pid:
        spawn(runtime, "api", [str(ROOT / ".venv/bin/python"), "-m", "pivot_app.main"], env)
    for _ in range(100):
        if http_status(http_port, "/pivot2/") == 200 and http_status(http_port, "/pivot2/api/health") == 200:
            break
        time.sleep(0.1)
    else:
        raise InstallBlocked("Pivot2 一体入口未就绪；详见独立运行目录日志。")
    if http_status(http_port, "/magpie/api/state") != 401:
        raise InstallBlocked("同源匿名管理请求未返回 401；安装已阻塞。")


def install(args: argparse.Namespace) -> dict[str, object]:
    instance = prepare(args)
    home, runtime = args.home.resolve(), args.runtime.resolve()
    env_values = service_values(args, home, runtime, instance)
    subprocess.run(["npm", "ci", "--no-audit", "--no-fund"], cwd=ROOT / "frontend", check=True)
    subprocess.run(["npm", "run", "build"], cwd=ROOT / "frontend", check=True)
    render(ROOT / "deploy/integrated.local.conf", runtime / "nginx.conf", {"ROOT": ROOT, "RUNTIME": runtime, "HTTP_PORT": args.http_port, "API_PORT": args.api_port, "WEB_PORT": instance.web})
    run(["nginx", "-t", "-c", str(runtime / "nginx.conf")])
    sys.path.insert(0, str(ROOT))
    from scripts.dev_server import ensure_pg_and_migrate
    pgdata = home / ".local/share/pivot2/postgres"
    previous_cwd = Path.cwd()
    try:
        os.chdir(ROOT)
        _, dsn = ensure_pg_and_migrate(pgdata, "pivot2")
    finally:
        os.chdir(previous_cwd)
    env_values.update({"PIVOT_DATABASE_URL": dsn, "PIVOT_ARTIFACTS_DIR": str(home / ".local/share/pivot2/artifacts"), "PIVOT_ATTACHMENTS_DIR": str(home / ".local/share/pivot2/attachments")})
    write_env(runtime, env_values)
    start_services(runtime, home, instance, env_values, service_env(home, env_values), args.http_port)
    return {"entry": f"http://127.0.0.1:{args.http_port}/pivot2/", "magpie": {"version": instance.version, "reused": not instance.owned, "gateway": f"127.0.0.1:{instance.gateway}", "web": f"127.0.0.1:{instance.web}"}, "credential_path": str(runtime / "magpie-web.key") if instance.owned else "existing Magpie credential store", "shared_nginx_changed": False}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--runtime", type=Path, default=ROOT / ".runtime")
    parser.add_argument("--magpie-binary", type=Path)
    parser.add_argument("--gateway-port", type=int, default=3425)
    parser.add_argument("--web-port", type=int, default=3430)
    parser.add_argument("--http-port", type=int, default=3645)
    parser.add_argument("--api-port", type=int, default=8442)
    parser.add_argument("--model-token-file", type=Path)
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--restart", action="store_true")
    args = parser.parse_args()
    if args.stop or args.restart:
        for name in ("nginx", "api", "magpie"):
            stop(args.runtime.resolve(), name)
        if args.stop:
            return 0
    print(json.dumps(install(args), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except InstallBlocked as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        raise SystemExit(1)
    except (subprocess.CalledProcessError, OSError) as exc:
        print(f"BLOCKED: {type(exc).__name__}；详见隔离运行目录日志。", file=sys.stderr)
        raise SystemExit(1)
