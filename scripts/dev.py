"""Worktree-scoped entry point. Keep the bootstrap usable without any packages."""

import argparse
import fcntl
import hashlib
import json
import os
import platform
import secrets
import shutil
import socket
import subprocess
import sys
import webbrowser
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "frontend"
RUN = ROOT / ".artifacts/dev"
VENV = ROOT / ".venv"
PY = VENV / "bin/python"
MODULES = WEB / "node_modules"
HOST = "127.0.0.1"
API = f"http://{HOST}:8441"
ORIGIN = f"http://{HOST}:4174"
MAGPIE_PORT = 3425
MAGPIE_WEB_PORT = 3430
DEFAULT_LOCAL_MODEL = "workbuddy/hy4std"
LOG = RUN / "stack.log"


def _magpie_probe(port: int = MAGPIE_PORT, token: str = "") -> tuple[int, list[str]]:
    conn = HTTPConnection(HOST, port, timeout=1.5)
    try:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        conn.request("GET", "/v1/models", headers=headers)
        response = conn.getresponse()
        body = response.read()
        if response.status != 200:
            return response.status, []
        payload = json.loads(body)
        items = payload.get("data", []) if isinstance(payload, dict) else []
        ids = [item["id"] for item in items if isinstance(item, dict) and isinstance(item.get("id"), str)]
        return 200, ids
    except (OSError, ValueError, HTTPException):
        return 0, []
    finally:
        conn.close()


def _magpie_status(magpie_bin: str, port: int = MAGPIE_PORT) -> dict | None:
    try:
        result = subprocess.run([magpie_bin, "status", "--json", "--addr", f"{HOST}:{port}"],
                                capture_output=True, text=True, timeout=3, check=False)
        if result.returncode != 0:
            return None
        data = json.loads(result.stdout)
        return data if isinstance(data, dict) and data.get("running") is True else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _read_private_key(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        return ""
    meta = path.stat()
    if meta.st_uid != os.getuid() or meta.st_mode & 0o077:
        raise RuntimeError(f"Refusing insecure key file permissions: {path}")
    return path.read_text(encoding="utf-8").strip()


def _write_private_key(path: Path, token: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix(".tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(tmp, flags, 0o600)
    try:
        os.write(fd, (token + "\n").encode("utf-8"))
    finally:
        os.close(fd)
    os.replace(tmp, path)


def _register_magpie_key(magpie_bin: str, token: str) -> bool:
    for name in ("pivot-local", f"pivot-local-{secrets.token_hex(4)}"):
        result = subprocess.run([magpie_bin, "gateway-key", "add", name, "--key", "-"],
                                input=token + "\n", text=True, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE, timeout=5, check=False)
        if result.returncode == 0:
            return True
        if "exist" not in (result.stderr or "").lower():
            return False
    return False


def local_magpie_env(run_dir: Path = RUN, *, port: int = MAGPIE_PORT) -> dict[str, str]:
    status_code, _ = _magpie_probe(port)
    if status_code == 0:
        return {}
    magpie_bin = shutil.which("magpie")
    if not magpie_bin or not _magpie_status(magpie_bin, port):
        return {}
    key_path = run_dir / "magpie-gateway.key"
    token = _read_private_key(key_path)
    if token:
        code, model_ids = _magpie_probe(port, token)
        if code != 200:
            token = ""
    if not token:
        candidate = secrets.token_urlsafe(32)
        if not _register_magpie_key(magpie_bin, candidate):
            raise RuntimeError("Failed to register dedicated Magpie gateway key via `magpie gateway-key add`")
        code, model_ids = _magpie_probe(port, candidate)
        if code != 200:
            raise RuntimeError(f"Registered Magpie gateway key rejected by {HOST}:{port} (HTTP {code})")
        _write_private_key(key_path, candidate)
        token = candidate
    env = {"PIVOT_MAGPIE_URL": f"http://{HOST}:{port}", "PIVOT_MAGPIE_TOKEN": token}
    web_key_path = run_dir / "magpie-web.key"
    web_key = _read_private_key(web_key_path)
    if len(web_key) < 32:
        web_key = secrets.token_urlsafe(32)
        _write_private_key(web_key_path, web_key)
    env.update(
        PIVOT_MAGPIE_WEB=f"http://{HOST}:{MAGPIE_WEB_PORT}",
        PIVOT_MODEL_CONSOLE_MODE="same-origin",
        PIVOT_MODEL_CONSOLE_BACKEND=f"http://{HOST}:{MAGPIE_WEB_PORT}",
        PIVOT_MODEL_CONSOLE_KEY_FILE=str(web_key_path),
    )
    if DEFAULT_LOCAL_MODEL in model_ids:
        env["PIVOT_ROUTER_MODEL"] = DEFAULT_LOCAL_MODEL
    return env


def _magpie_doctor() -> None:
    code, model_ids = _magpie_probe(MAGPIE_PORT)
    magpie_bin = shutil.which("magpie")
    status = _magpie_status(magpie_bin, MAGPIE_PORT) if magpie_bin and code else None
    key_path = RUN / "magpie-gateway.key"
    key_state = "ready" if key_path.is_file() and not key_path.is_symlink() else "created on ./pivot dev"
    if status:
        role = status.get("role", "unknown")
        version = status.get("version", "unknown")
        print(f"Magpie: http://{HOST}:{MAGPIE_PORT} (running, {role} {version}, models={len(model_ids)}, key={key_state})")
    elif code:
        print(f"Magpie: port {MAGPIE_PORT} answered HTTP {code} (CLI status unavailable)")
    else:
        print(f"Magpie: not reachable on http://{HOST}:{MAGPIE_PORT} (./pivot dev will run offline)")
    web_state = "free (started by ./pivot dev)" if available(MAGPIE_WEB_PORT) else "listening"
    print(f"Magpie Web: http://{HOST}:{MAGPIE_WEB_PORT} ({web_state})")
    claude_bin = shutil.which("claude")
    managed = Path.home() / ".config/pivot2/managed-worker/pivot2.toml"
    print(f"Local Worker CLI: {claude_bin or 'missing'}  Managed config: {'present' if managed.is_file() else 'not enrolled yet'}")


def isolated_env(*, dev=True, models=False):
    env = {k: os.environ[k] for k in ("HOME", "PATH", "LANG", "LC_ALL", "TMPDIR", "TERM") if k in os.environ}
    env.update(PYTHONPATH=str(ROOT), PIVOT_LOCAL_DEV="1")
    if dev:
        env.update(PIVOT_API_BASE=API, PIVOT_MAGPIE_URL="http://127.0.0.1:1", PIVOT_PORT="4174",
                   PIVOT_ATTACHMENTS_DIR=str(RUN / "attachments"), PIVOT_ARTIFACTS_DIR=str(RUN / "blobs"))
    if models:
        if not all(os.environ.get(k) for k in ("PIVOT_MAGPIE_URL", "PIVOT_MAGPIE_TOKEN")):
            raise SystemExit("--models needs an approved local PIVOT_MAGPIE_URL and PIVOT_MAGPIE_TOKEN")
        for key in ("PIVOT_MAGPIE_URL", "PIVOT_MAGPIE_TOKEN", "PIVOT_ROUTER_MODEL"):
            if key in os.environ:
                env[key] = os.environ[key]
    if not dev:
        for key in ("PIVOT_PLAYWRIGHT_MODULE", "PIVOT_ONBOARDING_CHROMIUM", "PIVOT_ONBOARDING_LIVE"):
            if key in os.environ:
                env[key] = os.environ[key]
    return env


def browser_env():
    env = isolated_env(dev=False)
    if not env.get("PIVOT_PLAYWRIGHT_MODULE"):
        candidate = WEB / "node_modules/@playwright/test/index.mjs"
        if candidate.is_file():
            env["PIVOT_PLAYWRIGHT_MODULE"] = str(candidate)
    if not env.get("PIVOT_ONBOARDING_CHROMIUM"):
        chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        cache = Path.home() / "Library/Caches/ms-playwright"
        found = []
        if cache.is_dir():
            found = sorted(cache.glob("chromium-*/chrome-*/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"))
        if not found and cache.is_dir():
            found = sorted(cache.glob("chromium-*/chrome-*/chrome"))
        if found:
            env["PIVOT_ONBOARDING_CHROMIUM"] = str(found[-1])
        elif chrome.is_file():
            env["PIVOT_ONBOARDING_CHROMIUM"] = str(chrome)
    return env


def logs(args):
    if not LOG.is_file():
        raise SystemExit("No local stack log yet (.artifacts/dev/stack.log)")
    tail = ["-n", "120"]
    if "-f" in args or "--follow" in args:
        tail.append("-f")
    return subprocess.call(["tail", *tail, str(LOG)])


def fingerprint(*files):
    return hashlib.sha256(b"\0".join(path.read_bytes() for path in files)).hexdigest()


def current(directory, digest):
    stamp = directory / ".pivot-deps"
    return stamp.is_file() and stamp.read_text() == digest


def prepare(python=True, node=True):
    if sys.version_info[:2] not in {(3, 11), (3, 12)}:
        raise SystemExit("Install Python 3.12 or 3.11 (brew install python@3.12)")
    if python:
        deps = fingerprint(ROOT / "pyproject.toml")
        if not PY.is_file():
            subprocess.run([sys.executable, "-m", "venv", VENV], check=True)
        if not current(VENV, deps):
            subprocess.run([PY, "-m", "pip", "install", "-e", ".[im,test]"], check=True)
            (VENV / ".pivot-deps").write_text(deps)
    if node:
        deps = fingerprint(WEB / "package.json", WEB / "package-lock.json")
        if not current(MODULES, deps) or not (MODULES / ".bin/vite").is_file():
            subprocess.run(["npm", "ci", "--prefer-offline", "--no-audit", "--no-fund"],
                           cwd=WEB, check=True)
            (MODULES / ".pivot-deps").write_text(deps)


def available(port):
    with socket.socket() as sock:
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((HOST, port))
            return True
        except OSError:
            return False


def healthy():
    conn = HTTPConnection(HOST, 4174, timeout=1)
    try:
        conn.request("GET", "/pivot2/api/health")
        response = conn.getresponse()
        if response.status != 200:
            return False
        result = json.load(response)
        return result.get("contract") == "pivot2" and result.get("ok") is True
    except (OSError, ValueError, HTTPException):
        return False
    finally:
        conn.close()


def doctor():
    sys.stdout.reconfigure(line_buffering=True)
    print(f"{platform.system()} {platform.machine()} Python {platform.python_version()}")
    ready = sys.version_info[:2] in {(3, 11), (3, 12)}
    if not ready:
        print("Install Python 3.12 or 3.11")
    for command in ("node", "npm", "openssl"):
        if shutil.which(command):
            flag = "version" if command == "openssl" else "--version"
            version = subprocess.check_output([command, flag], text=True).strip()
            print(command, version)
            if command == "openssl" and not version.startswith("OpenSSL "):
                print("Installer tests need OpenSSL 3+ on PATH (brew install openssl@3)")
                ready = False
        else:
            ready = False
            print(f"{command} missing. Install OpenSSL 3+, Node.js 24 and npm")
    for name, path in (("Python", PY), ("Vite", MODULES / ".bin/vite")):
        if not path.is_file():
            print(f"{name} missing. ./pivot dev will install it")
        else:
            print(f"{name} installed in this worktree")
    if PY.is_file():
        check = subprocess.run([PY, "-c", "import pgserver,fastapi,psycopg,uvicorn;"
                                "from pgserver._commands import POSTGRES_BIN_PATH;"
                                "import subprocess; subprocess.run([POSTGRES_BIN_PATH/'postgres','-V'],check=True)"],
                               env=isolated_env(), stderr=subprocess.DEVNULL)
        if check.returncode:
            ready = False
            print("Python packages missing. Install .[im,test] into .venv")
    print("Database:", "initialized" if (RUN / "pg/PG_VERSION").exists() else "created by ./pivot dev",
          "in .artifacts/dev/pg (Unix socket only)")
    for port in (8441, 4174):
        print(f"{HOST}:{port}", "free" if available(port) else "occupied")
    _magpie_doctor()
    print("Configuration: worktree database; auto-connects verified local Magpie unless --offline")
    if PY.is_file():
        ready &= subprocess.run([PY, "-m", "scripts.dev_stack", "status"], env=isolated_env()).returncode == 0
    return int(not ready)


def login():
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(2)
        sock.connect(".artifacts/dev/login.sock")
        ticket = sock.recv(43, socket.MSG_WAITALL).decode()
    if len(ticket) != 43 or not webbrowser.open(ORIGIN + "/pivot2/api/dev/login#" + ticket):
        raise SystemExit("Cannot open the system browser. Retry ./pivot login")


def tests(args):
    suite = args[0] if args else "all"
    extra = args[1:]
    lint_targets = [
        "pivot_ai", "pivot_app", "pivot_cloud", "pivot_im",
        "pivot_ledger", "pivot_loop", "pivot_release_update", "pivot_tools", "pivot_worker",
        "deploy", "scripts", "install",
    ]
    commands = {
        "backend": ([PY, "-m", "pytest", "--ignore=tests/acceptance", "--ignore=tests/touchstone",
                     "--ignore=tests/test_onboarding_browser.py"], ROOT),
        "acceptance": ([PY, "-m", "pytest", "tests/acceptance", "-q"], ROOT),
        "touchstone": ([PY, "-m", "pytest", "tests/touchstone", "-q"], ROOT),
        "shape": ([PY, "scripts/check_shape.py"], ROOT),
        "ruff": ([PY, "-m", "ruff", "check", *lint_targets, "--extend-select", "E9,F821,F841"], ROOT),
        "frontend": (["npm", "test", "--"], WEB),
        "typecheck": (["npm", "run", "typecheck", "--"], WEB),
        # The browser suite is an explicit Playwright-backed acceptance module.
        # It skips when the local Chromium module is not provisioned instead of
        # pointing at a deleted helper script.
        "browser": ([PY, "-m", "pytest", "tests/test_onboarding_browser.py", "-q"], ROOT),
    }
    if (suite not in commands and suite not in {"all", "fast"}) or (suite in {"all", "fast"} and extra):
        raise SystemExit("usage: ./pivot test [all | fast | backend | acceptance | touchstone | shape | ruff | frontend | typecheck | browser] [arguments]")
    need_python = suite not in {"typecheck", "frontend"}
    need_node = suite in {"all", "fast", "frontend", "typecheck", "browser"}
    prepare(python=need_python, node=need_node)
    selected = ["ruff", "shape", "typecheck", "frontend"] if suite == "fast" else (list(commands) if suite == "all" else [suite])
    failed = []
    for name in selected:
        command, cwd = commands[name]
        print(f"→ ./pivot test {name}", flush=True)
        env = browser_env() if name == "browser" else isolated_env(dev=False)
        if subprocess.run(command + extra, cwd=cwd, env=env).returncode:
            failed.append(name)
    if failed:
        print("Failed suites:", ", ".join(failed), file=sys.stderr)
    return int(bool(failed))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="Pivot2 — see docs/local-dev.md")
    parser.add_argument("action", choices=("doctor", "dev", "login", "stop", "logs", "check", "test", "build", "release", "slot", "plugin"))
    parser.add_argument("args", nargs=argparse.REMAINDER)
    parsed = parser.parse_args()
    action, args = parsed.action, parsed.args
    for path in (VENV, MODULES, RUN, RUN / "pg", RUN / "blobs", RUN / "attachments"):
        if path.resolve() != path:
            raise SystemExit(f"Refusing shared or symlinked path {path.relative_to(ROOT)}")
    if action == "doctor":
        return doctor()
    if action == "logs":
        return logs(args)
    if action == "check":
        return tests(["fast", *args])
    if action == "test":
        return tests(args)
    if action == "slot":
        return subprocess.call([sys.executable, "-m", "deploy.slot_engine", *args], env={**os.environ, "PYTHONPATH": str(ROOT)})
    if action == "plugin":
        py_bin = str(PY) if PY.is_file() else sys.executable
        return subprocess.call([py_bin, "-m", "scripts.pivot_plugin", *args], env={**os.environ, "PYTHONPATH": str(ROOT)})
    if action == "release" and "--check" in args:
        # The controller preflight is stdlib-only. Do not install or rebuild on a check.
        return subprocess.call([sys.executable, "-I", "scripts/pivot_production_release.py", action, *args])
    if action in {"build", "release"}:
        prepare()
        return subprocess.call([PY, "scripts/pivot_production_release.py", action, *args])
    if action == "stop" and not (RUN / "processes.json").exists():
        return 0
    if action in {"stop", "login"} and not PY.is_file():
        raise SystemExit("No local virtual environment")
    RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (RUN / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        env = isolated_env(models="--models" in args)
        if action == "dev":
            prepare()
            if "--models" not in args and "--offline" not in args:
                try:
                    magpie_env = local_magpie_env()
                except RuntimeError as exc:
                    raise SystemExit(f"Magpie setup failed: {exc}") from None
                if magpie_env:
                    env.update(magpie_env)
                    host = urlsplit(magpie_env["PIVOT_MAGPIE_URL"]).netloc
                    print(f"Magpie: connected to http://{host}", flush=True)
                else:
                    print(f"Magpie: not detected on http://{HOST}:{MAGPIE_PORT}; running without model gateway", flush=True)
        return subprocess.call([PY, "-m", "scripts.dev_stack", action, *args], env=env)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"Pivot failed ({type(exc).__name__}: {exc}). Run ./pivot doctor") from None
