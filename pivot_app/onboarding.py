"""Executor class presets and one-click onboarding renderers (ADR-0005 §1-3, §9).

All product copy lives here; the UI only displays the returned command/prompt.
Local executor-local-setup writes Magpie + worker state on this machine (no clipboard).
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import tomllib
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

KNOWN_CLASSES: tuple[str, ...] = ("claude-code", "codex", "pi", "cursor")
MAGPIE_AGENTS = {"claude-code": "claude", "codex": "codex", "pi": "pi", "cursor": "cursor"}
DEFAULT_MODEL = "workbuddy/hy4std"
FALLBACK_MODEL = "workbuddy/hy4flash"
JOIN_CODE_TTL_S = 1800
MAX_ACTIVE_JOIN_CODES = 5
ROOT = Path(__file__).resolve().parents[1]

CLASS_LABELS = {"claude-code": "Claude Code", "codex": "Codex", "pi": "Pi", "cursor": "Cursor CLI"}
CLASS_VERSION_CHECKS = {
    "claude-code": "claude --version",
    "codex": "codex --version",
    "pi": "pi --version",
    # `cursor-agent --version` is the CLI shipped by Cursor; the `cursor` GUI binary is not a CLI.
    "cursor": "cursor-agent --version",
}

_REMOTE_TEMPLATE = """你是这台远程 macOS 或 Linux 机器上的配置助手。请把这台机器接入 Pivot2 的执行机体系。模型线路与控制面本机统一：都经这台机器自己的 Magpie 网关（127.0.0.1:3425）。不要单独登录 Claude Code、Codex 或 Pi（不要执行 /login，不要绑定厂商官方账号），也不要改接其它模型网关。

【接入信息】
- 控制面：{server}
- 一次性接入码：{join_code}（30 分钟内有效，只能使用一次）
- 要启用的工具类（按工具类配置；同一工具类下可以有多台执行机，不必逐台区分）：
{class_catalog}

【硬性约束】
- 所有命令都在这台远程机器上执行。先确认系统与 Python 3.11+；执行机自动上报系统，不能手工伪装。
- macOS 仅支持首次接入；若 ~/.config/pivot2/worker 已存在，立即停止，不改绑、不重启。若下载或校验失败，仅请用户核对本次创建的目录，不要覆盖或删除。
- 模型只经 Magpie 路由，模型 ID 必须与上面列出的控制面档案一致；不要自行更换模型。
- 不要把这台机器的 3425 端口暴露到机器之外（不放行防火墙、不加反向代理、不挂公网预览）。
- 不要打印任何令牌、口令或密钥的值。
- 失败就停下，把失败的那条命令与报错原文贴回来，不要绕过（不改用明文 HTTP、不跳过 sha256 校验、不手写凭据文件）。

【步骤】
1. 确认模型网关 Magpie
   已安装则直接进入第 2 步；否则用已批准的 Magpie 安装包按默认方案安装。
   完成后 `magpie status` 应显示网关在 127.0.0.1:3425。

2. 让这台机器跟随主控的模型目录，保证模型 ID 与控制面一致
   信任主控证书。若还未开同步，向用户索取同步地址、用户名与口令（不要写进对话），再执行 `magpie webdav on <同步地址>`。
   随后依次执行 `magpie webdav follow on`、`magpie webdav set usage=yes`、`magpie webdav auto 3`、`magpie webdav now`。
   确认这台机器是「跟随服务器」。若提示会把这里的配置推上服务器，立即 `magpie webdav undo` 并停止。

3. 按工具类接入 Magpie 模型路由（与本机同一套管线）
{class_steps}
   然后执行 `magpie ls`，确认上列工具类都指向对应模型（即已切到本机 127.0.0.1:3425 网关）。不要为这些 CLI 单独登录。

4. 接入 Pivot2 执行机
   脚本只用 python3 标准库、curl 和 tar：下载执行机包并校验 sha256、写 0600 凭据、写执行机配置、装守护进程。
{command}

5. 自检（只读，不要调用模型）
   - `magpie status`：网关在 127.0.0.1:3425
   - `magpie ls`：本次启用的工具类已指向第 3 步的模型
   - 各工具类版本命令有输出：{version_checks}
   - 检查进程：Linux 使用 systemd 时确认 `systemctl --user is-active pivot2-worker` 为 active；macOS 或没有 systemd 时确认 `~/.config/pivot2/worker/worker.pid` 记录的进程仍在
   - 控制面可达：`curl -fsS {server}/api/health` 有响应
   - 执行机配置 `~/.config/pivot2/worker/pivot2.toml` 的 executors 包含本次工具类，且 gateway_url 为 http://127.0.0.1:3425（不要打开或输出凭据文件）

6. 回报四件事
   worker_id；已启用的工具类与 CLI 版本；上述自检每一项的通过/失败；启动方式（macOS 独立会话，不随开机自启；Linux 使用 systemd --user 或 nohup）。
   不要输出接入码、凭据、同步口令或网关 key。
"""


_BOOTSTRAP_TEMPLATE = """#!/usr/bin/env bash
# Pivot2 worker bootstrap: python3 stdlib + curl + tar only; no pip, no sudo.
set -euo pipefail
PKG_SHA256="__PKG_SHA256__"
SERVER=""
JOIN_CODE=""
EXECUTORS="claude-code"
while [ $# -gt 0 ]; do
  case "$1" in
    --server) SERVER="$2"; shift 2 ;;
    --join-code) JOIN_CODE="$2"; shift 2 ;;
    --executors) EXECUTORS="$2"; shift 2 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done
[ -n "$SERVER" ] || { echo "--server required" >&2; exit 2; }
STATE_DIR="${HOME}/.config/pivot2/worker"
BIN_DIR="$STATE_DIR/bin"
if [ "$(uname -s)" = Darwin ]; then
  umask 077
  python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else "Python 3.11+ required")'
  mkdir -p "${HOME}/.config/pivot2"
  mkdir "$STATE_DIR" || { echo "new worker directory required; existing setup unchanged. Inspect any prior failed setup without overwriting or deleting it." >&2; exit 1; }
  mkdir "$BIN_DIR"
  cd "$BIN_DIR"
  unset PYTHONPATH
  TMP_PKG="$(mktemp "${STATE_DIR}/package.XXXXXXXX")"
else
  mkdir -p "$BIN_DIR" && chmod 700 "$STATE_DIR" "$BIN_DIR"
  TMP_PKG="$(mktemp "${STATE_DIR}/package.XXXXXX.tar.gz")"
fi
trap 'rm -f "$TMP_PKG"' EXIT
curl -fsSL "$SERVER/api/v1/user/worker-package" -o "$TMP_PKG"
python3 -c 'import hashlib,sys; d=open(sys.argv[1],"rb").read(); assert hashlib.sha256(d).hexdigest()==sys.argv[2], "sha256 mismatch"' "$TMP_PKG" "$PKG_SHA256"
tar -xzf "$TMP_PKG" -C "$BIN_DIR"
export PYTHONPATH="$BIN_DIR${PYTHONPATH:+:$PYTHONPATH}"
if [ ! -s "$STATE_DIR/enrollment.json" ]; then
  [ -n "$JOIN_CODE" ] || { echo "--join-code required for first enrollment" >&2; exit 2; }
  python3 -m pivot_worker enroll --server "$SERVER" --join-code "$JOIN_CODE" --state-dir "$STATE_DIR"
fi
python3 -m pivot_worker setup --server "$SERVER" --join-code "$JOIN_CODE" --executors "$EXECUTORS" --state-dir "$STATE_DIR"
if [ "$(uname -s)" = Darwin ]; then
  python3 - "$STATE_DIR" <<'PYWORKER'
from pathlib import Path
import subprocess, sys
state = Path(sys.argv[1])
args = [sys.executable, "-m", "pivot_worker", "run", "--config", str(state / "pivot2.toml")]
with (state / "worker.log").open("xb") as log, (state / "worker.pid").open("x") as pid:
    worker = subprocess.Popen(args, start_new_session=True, stdin=subprocess.DEVNULL,
                              stdout=log, stderr=subprocess.STDOUT)
    try:
        pid.write(str(worker.pid))
        pid.flush()
    except OSError:
        worker.terminate()
        raise
    print("worker process started; verify the first report before dispatch")
PYWORKER
elif [ -d /run/systemd/system ] && systemctl --user show-environment >/dev/null 2>&1; then
  UNIT_DIR="${HOME}/.config/systemd/user"
  mkdir -p "$UNIT_DIR"
  cat > "$UNIT_DIR/pivot2-worker.service" <<UNIT
[Unit]
Description=Pivot2 worker
[Service]
Environment=PYTHONPATH=$BIN_DIR
ExecStart=/usr/bin/env python3 -m pivot_worker run --config $STATE_DIR/pivot2.toml
Restart=always
[Install]
WantedBy=default.target
UNIT
  systemctl --user daemon-reload
  systemctl --user enable --now pivot2-worker.service
  echo "worker started via systemd --user"
else
  PID_FILE="$STATE_DIR/worker.pid"
  if [ -s "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
    kill -- "-$(cat "$PID_FILE")" 2>/dev/null || kill "$(cat "$PID_FILE")" 2>/dev/null || true
  fi
  setsid nohup python3 -m pivot_worker run --config "$STATE_DIR/pivot2.toml" >> "$STATE_DIR/worker.log" 2>&1 &
  echo $! > "$PID_FILE"
  echo "worker started via setsid/nohup pid=$(cat "$PID_FILE")"
fi
echo "bootstrap done; state=$STATE_DIR executors=$EXECUTORS"
"""


def default_profile() -> dict:
    """ADR §1 JSON shape; stored under settings(namespace="executor", key=<class>)."""
    return {
        "model": DEFAULT_MODEL,
        "fallback_model": FALLBACK_MODEL,
        "allowed_access": ["readonly"],
        "max_concurrent": 1,
        "timeout_s": 900,
        "effort": "low",
        "heartbeat_interval_s": 5,
        "enabled": True,
    }


def validate_classes(classes: list[str] | tuple[str, ...]) -> list[str]:
    """Order-preserving de-duplication; any known class (up to len(KNOWN_CLASSES)), nothing else."""
    out: list[str] = []
    for cls in classes:
        if cls not in KNOWN_CLASSES or len(out) >= len(KNOWN_CLASSES):
            raise ValueError(f"unknown executor class: {cls}")
        if cls not in out:
            out.append(cls)
    if not out:
        raise ValueError("at least one executor class required")
    return out


def validate_server(server: str) -> str:
    """Keep the rendered shell command free of quoting surprises."""
    parsed = urlparse(server)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or any(c in server for c in " \t\n'\"$;|&<>`"):
        raise ValueError("invalid server origin")
    return server.rstrip("/")


def _class_model(classes: list[str], models: dict[str, str]) -> str:
    """The configured profile model, when every class agrees; otherwise the hy4 default."""
    ids = {str(models.get(c, DEFAULT_MODEL) or DEFAULT_MODEL) for c in validate_classes(classes)}
    only = next(iter(ids)) if len(ids) == 1 else ""
    return only if only and all(ch.isalnum() or ch in "/._-@" for ch in only) and len(only) <= 128 else DEFAULT_MODEL


def magpie_lines(classes: list[str], models: dict[str, str] | None = None) -> list[str]:
    model = _class_model(classes, models or {})
    return [f"magpie {MAGPIE_AGENTS[cls]} {model}" for cls in validate_classes(classes)]


def bootstrap_command(server: str, join_code: str, classes: list[str]) -> str:
    return (
        f"curl -fsSL {validate_server(server)}/api/v1/user/worker-bootstrap.sh | bash -s -- "
        f"--server {server.rstrip('/')} --join-code {join_code} --executors {','.join(validate_classes(classes))}"
    )


def render_local_command(server: str, join_code: str, classes: list[str], models: dict[str, str] | None = None) -> str:
    """One shell-friendly line: Magpie class wiring, then the form-the-walker bootstrap."""
    validate_server(server)
    return " && ".join([*magpie_lines(classes, models), bootstrap_command(server, join_code, classes)])


def render_remote_prompt(server: str, join_code: str, classes: list[str], models: dict[str, str] | None = None) -> str:
    """One maintained remote prompt (ADR §3): per-class Magpie wiring on the shared model pipeline."""
    known = validate_classes(classes)
    root = validate_server(server)
    catalog = "\n".join(
        f"   - {CLASS_LABELS[c]}（{c}）：Magpie 模型 {_class_model([c], models or {})}" for c in known
    )
    steps = "\n".join(
        f"   - {CLASS_LABELS[c]}：`magpie {MAGPIE_AGENTS[c]} {_class_model([c], models or {})}`，"
        f"再确认 `{CLASS_VERSION_CHECKS[c]}` 有输出"
        for c in known
    )
    return _REMOTE_TEMPLATE.format(
        server=root,
        join_code=join_code,
        class_catalog=catalog,
        class_steps=steps,
        version_checks="、".join(f"`{CLASS_VERSION_CHECKS[c]}`" for c in known),
        command="   " + bootstrap_command(root, join_code, known),
    )


@lru_cache(maxsize=2)
def worker_package(root: str) -> tuple[bytes, str]:
    """Deterministic gzip of pivot_worker/*.py (fixed order, mtime and modes)."""
    base = Path(root) / "pivot_worker"
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tf:
            for path in sorted(base.glob("*.py")):
                ti = tarfile.TarInfo(name=f"pivot_worker/{path.name}")
                data = path.read_bytes()
                ti.size, ti.mtime, ti.mode = len(data), 0, 0o644
                tf.addfile(ti, io.BytesIO(data))
    raw = buf.getvalue()
    return raw, hashlib.sha256(raw).hexdigest()


def package_bytes() -> bytes:
    return worker_package(str(ROOT))[0]


def package_sha256() -> str:
    return worker_package(str(ROOT))[1]


def render_bootstrap_script() -> str:
    return _BOOTSTRAP_TEMPLATE.replace("__PKG_SHA256__", package_sha256())



# --- Local one-click setup (ADR-0005 §2 same-host exception) -------------------
# ADR-0005 §2 normally rejects "control plane runs pivot_worker setup server-side".
# Same-host loopback (control plane + Magpie on 127.0.0.1) is an explicit exception:
# POST /api/v1/user/executor-local-setup may subprocess Magpie CLI + enroll/setup the
# local worker. Remote machines still use join-code prompts only. Magpie :3425 has no
# HTTP "set agent model" API — CLI is the source of truth. materialize_claude_config
# remains job-isolation only and is NOT used by this Settings path. Never guide /login.

MODEL_LABELS: dict[str, str] = {
    "workbuddy/hy4std": "混元4 标准",
    "workbuddy/hy4flash": "混元4 快速",
}

LOCAL_WORKER_STATE = Path.home() / ".config" / "pivot2" / "worker"
_VENDOR_PREFIXES = ("magpie/workbuddy/", "workbuddy/", "magpie/")


class LocalSetupError(RuntimeError):
    """Step failure with Chinese message; caller may still return fallback command."""

    def __init__(self, message: str, steps: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.steps = list(steps or [])


# Back-compat alias used by early SA-20 drafts
ApplyLocalError = LocalSetupError


def friendly_model_label(model: str) -> str:
    """UI-only label: never surface vendor prefixes like workbuddy/."""
    raw = (model or "").strip()
    if not raw:
        return "自定义模型"
    if raw in MODEL_LABELS:
        return MODEL_LABELS[raw]
    rest = raw
    for prefix in _VENDOR_PREFIXES:
        if rest.startswith(prefix):
            rest = rest[len(prefix):]
            break
    if rest in MODEL_LABELS:
        return MODEL_LABELS[rest]
    if rest in {"hy4std"}:
        return "混元4 标准"
    if rest in {"hy4flash"}:
        return "混元4 快速"
    if "/" in raw and rest == raw:
        return "自定义模型"
    return rest or "自定义模型"


def resolve_magpie_bin(explicit: str | None = None) -> str:
    from pivot_app.settings import configured_magpie_bin
    candidate = (explicit or configured_magpie_bin()).strip()
    if candidate:
        return candidate
    found = shutil.which("magpie")
    if not found:
        raise LocalSetupError("未找到 magpie 命令，请确认本机已安装 Magpie 且在 PATH 中。")
    return found


def bind_magpie(
    executor_class: str,
    model: str,
    *,
    magpie_bin: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """Run `magpie {agent} {model}` on this machine (CLI is the config source of truth)."""
    known = validate_classes([executor_class])[0]
    agent = MAGPIE_AGENTS[known]
    safe_model = _class_model([known], {known: model})
    bin_path = resolve_magpie_bin(magpie_bin)
    cmd = [bin_path, agent, safe_model]
    cmd_display = f"magpie {agent} {safe_model}"
    run = runner or subprocess.run
    try:
        completed = run(cmd, check=False, capture_output=True, text=True, timeout=120)
    except FileNotFoundError as exc:
        raise LocalSetupError(f"无法启动 magpie：{exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise LocalSetupError("magpie 绑定超时，请稍后重试。") from exc
    stderr = (completed.stderr or "").strip()
    stdout = (completed.stdout or "").strip()
    if completed.returncode != 0:
        err = stderr or stdout or f"退出码 {completed.returncode}"
        raise LocalSetupError(
            f"Magpie 绑定失败：{err[:400]}",
            steps=[{"cmd": cmd_display, "ok": False, "stderr_excerpt": err[:400]}],
        )
    return {
        "cmd": cmd_display,
        "ok": True,
        "stderr_excerpt": (stderr or stdout)[:400],
    }


def _managed_config(server: str, state: Path, classes: list[str]) -> str:
    return "\n".join([
        f'server_url = {json.dumps(server, ensure_ascii=False)}',
        'name = "worker-local"',
        f'state_dir = {json.dumps(str(state), ensure_ascii=False)}',
        'gateway_url = "http://127.0.0.1:3425"',
        "executors = " + json.dumps(classes),
        "heartbeat_interval_s = 5.0",
        "readonly_only = true",
        "",
    ])


def check_local_config(state: Path, server: str) -> list[str]:
    """Only reconfigure a matching, locally managed file. Preserve custom labels and identities."""
    config, identity = state / "pivot2.toml", state / "enrollment.json"
    try:
        if any(p.is_symlink() for p in (state, config, identity)):
            raise ValueError
        if not config.exists() and not identity.exists():
            if state.exists() and any(state.iterdir()):
                raise ValueError
            return []
        info = json.loads(identity.read_text(encoding="utf-8"))
        if not isinstance(info, dict) or info.get("server_url") != server:
            raise ValueError
        if not all(isinstance(info.get(k), str) and info[k] for k in ("worker_id", "secret")):
            raise ValueError
        if not config.exists():
            return []
        data = tomllib.loads(config.read_text(encoding="utf-8"))
        classes = validate_classes(data["executors"])
        if data != tomllib.loads(_managed_config(server, state.resolve(), classes)):
            raise ValueError
        return classes
    except (OSError, ValueError, KeyError, TypeError):
        raise LocalSetupError("LOCAL_CONFIG_CONFLICT") from None


def write_local_worker_config(
    server: str,
    classes: list[str],
    *,
    state_dir: Path | None = None,
    worker_id: str = "",
    secret: str = "",
) -> dict[str, Any]:
    """Idempotent merge of classes into ~/.config/pivot2/worker (pivot_worker setup equivalent)."""
    root = validate_server(server)
    known = validate_classes(classes)
    target = (state_dir or LOCAL_WORKER_STATE).expanduser()
    merged = check_local_config(target, root)
    target.mkdir(parents=True, exist_ok=True)
    target.chmod(0o700)
    if worker_id and secret:
        try:
            with (target / "enrollment.json").open("x", encoding="utf-8") as out:
                os.fchmod(out.fileno(), 0o600)
                json.dump({"server_url": root, "worker_id": worker_id, "secret": secret}, out)
                out.write("\n")
        except FileExistsError:
            raise LocalSetupError("LOCAL_CONFIG_CONFLICT") from None
    ordered = [c for c in KNOWN_CLASSES if c in merged or c in known]
    toml_path = target / "pivot2.toml"
    toml_path.write_text(_managed_config(root, target.resolve(), ordered), encoding="utf-8")
    toml_path.chmod(0o600)
    return {
        "cmd": f"pivot_worker setup --executors {','.join(ordered)}",
        "ok": True,
        "stderr_excerpt": f"state_dir={target} executors={','.join(ordered)}",
    }


def local_executor_setup(
    classes: list[str],
    models: dict[str, str],
    *,
    server: str,
    also_enroll_worker: bool = True,
    state_dir: Path | None = None,
    magpie_bin: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    enroll_credential: tuple[str, str] | None = None,
    join_code_for_fallback: str = "jc_LOCAL",
) -> dict[str, Any]:
    """Same-host Magpie bind + worker setup. On failure, includes copyable `command` fallback.

    Does not call materialize_claude_config (job isolation only). Does not guide /login.
    """
    known = validate_classes(classes)
    resolved_models = {c: _class_model([c], {c: models.get(c, DEFAULT_MODEL)}) for c in known}
    steps: list[dict[str, Any]] = []
    # Fallback is Magpie CLI lines only — never invent a fake join_code for clipboard.
    # Full bootstrap still requires a real join-code via remote「复制远程配置说明」.
    fallback = " && ".join(magpie_lines(known, resolved_models))
    try:
        if also_enroll_worker:
            check_local_config((state_dir or LOCAL_WORKER_STATE).expanduser(), validate_server(server))
        for cls in known:
            steps.append(bind_magpie(cls, resolved_models[cls], magpie_bin=magpie_bin, runner=runner))
        if also_enroll_worker:
            wid, sec = enroll_credential or ("", "")
            target = (state_dir or LOCAL_WORKER_STATE).expanduser().resolve()
            if not wid and not (target / "enrollment.json").is_file():
                raise LocalSetupError(
                    "本机执行机尚未登记。请先完成一次接入，或由控制面在本机签发登记凭据后再试。",
                    steps=steps,
                )
            steps.append(
                write_local_worker_config(
                    server, known, state_dir=state_dir, worker_id=wid, secret=sec,
                )
            )
    except LocalSetupError as exc:
        merged_steps = list(exc.steps) if exc.steps else list(steps)
        # Prefer the exception's failing step when steps already contain it
        if not exc.steps:
            pass
        return {
            "ok": False,
            "classes": known,
            "models": resolved_models,
            "steps": merged_steps or steps,
            "error": exc.message,
            "command": None if exc.message == "LOCAL_CONFIG_CONFLICT" else fallback,
        }
    except ValueError as exc:
        return {
            "ok": False,
            "classes": known,
            "models": resolved_models,
            "steps": steps,
            "error": str(exc),
            "command": fallback,
        }
    return {
        "ok": True,
        "classes": known,
        "models": resolved_models,
        "steps": steps,
        "error": None,
        "command": None,
    }


def apply_local_executor(
    executor_class: str,
    model: str,
    *,
    server: str,
    also_enroll_worker: bool = True,
    state_dir: Path | None = None,
    magpie_bin: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    enroll_credential: tuple[str, str] | None = None,
) -> dict[str, Any]:
    """Single-class wrapper kept for unit helpers; prefer local_executor_setup."""
    result = local_executor_setup(
        [executor_class],
        {executor_class: model},
        server=server,
        also_enroll_worker=also_enroll_worker,
        state_dir=state_dir,
        magpie_bin=magpie_bin,
        runner=runner,
        enroll_credential=enroll_credential,
    )
    if not result["ok"]:
        raise LocalSetupError(result.get("error") or "本机配置失败", steps=list(result.get("steps") or []))
    known = result["classes"][0]
    return {
        "ok": True,
        "class": known,
        "magpie_agent": MAGPIE_AGENTS[known],
        "model": result["models"][known],
        "steps": result["steps"],
    }
