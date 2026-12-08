"""Executor class presets and one-click onboarding renderers (ADR-0005 §1-3, §9).

All product copy lives here; the UI only displays the returned command/prompt.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import tarfile
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

KNOWN_CLASSES: tuple[str, ...] = ("claude-code", "codex", "pi")
MAGPIE_AGENTS = {"claude-code": "claude", "codex": "codex", "pi": "pi"}
DEFAULT_MODEL = "workbuddy/hy4std"
FALLBACK_MODEL = "workbuddy/hy4flash"
JOIN_CODE_TTL_S = 1800
MAX_ACTIVE_JOIN_CODES = 5
ROOT = Path(__file__).resolve().parents[1]

_REMOTE_TEMPLATE = """把这台 Linux 机器接入 Pivot2 的执行机体系。控制面：{server}。一次性接入码：{join_code}。要启用的工具类：{classes}。

所有命令都在这台机器上执行。不要把本机 3425 端口暴露到机器之外（不放行防火墙、不加反向代理、不挂公网预览）。不要打印任何令牌、口令或密钥的值。失败就停下，把失败的那条命令与报错原文贴回来，不要绕过（不改用明文 HTTP、不跳过 sha256 校验、不手写凭据文件）。

1. 装模型网关 Magpie：本机已有则直接跳到第 2 步；否则用已批准的 AI 代理栈安装包（Magpie + WorkBuddy）按默认方案安装。完成后 `magpie status` 应显示网关在 127.0.0.1:3425。
2. 让本机跟随主控的模型目录，保证模型 ID 与控制面一致：信任主控证书；若还未开同步，向用户索取同步地址、用户名与口令（不要写进对话），`magpie webdav on`；随后依次 `magpie webdav follow on`、`magpie webdav set usage=yes`、`magpie webdav auto 3`、`magpie webdav now`。确认「本机」是「跟随服务器」；若提示会把本机配置推上服务器，立即 `magpie webdav undo` 并停止。
3. 把工具类接入 Magpie 模型路由并确认 CLI 可用：
{magpie_lines}
   然后 `magpie finalize`（把已装 CLI 切到 127.0.0.1:3425），并逐一确认 {version_checks} 有输出。
4. 接入 Pivot2（脚本只用 python3 标准库、curl 和 tar：下载执行机包并校验 sha256、写 0600 凭据、写执行机 TOML、装守护进程）：
{command}
5. 自检：`~/.config/pivot2/worker/bin` 下的执行机包可用后运行 doctor（只读 /v1/models，不调用模型）；确认 CLI 版本、Magpie 可达、档案里的模型在目录中、控制面可达、守护进程存活。
6. 回报四件事：worker_id；工具类与 CLI 版本；自检每一项的通过/失败；守护方式。不要输出接入码、凭据、同步口令或网关 key。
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
mkdir -p "$BIN_DIR" && chmod 700 "$STATE_DIR" "$BIN_DIR"
TMP_PKG="$(mktemp "${STATE_DIR}/package.XXXXXX.tar.gz")"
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
if [ -d /run/systemd/system ] && systemctl --user show-environment >/dev/null 2>&1; then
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
    """Order-preserving de-duplication; ±3 known classes, nothing else."""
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
    """One maintained prompt (ADR §3), extended with the third class and Magpie routing."""
    known = validate_classes(classes)
    checks = {"claude-code": "claude --version", "codex": "codex --version", "pi": "pi --version"}
    return _REMOTE_TEMPLATE.format(
        server=validate_server(server),
        join_code=join_code,
        classes=",".join(known),
        magpie_lines="\n".join(f"   `magpie {MAGPIE_AGENTS[c]} {_class_model(known, models or {})}`" for c in known),
        version_checks="、".join(f"`{checks[c]}`" for c in known),
        command="   " + bootstrap_command(server, join_code, known),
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
