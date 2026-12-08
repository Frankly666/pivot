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

CLASS_LABELS = {"claude-code": "Claude Code", "codex": "Codex", "pi": "Pi"}
CLASS_VERSION_CHECKS = {"claude-code": "claude --version", "codex": "codex --version", "pi": "pi --version"}

_REMOTE_TEMPLATE = """你是这台远程 Linux 机器上的配置助手。请把这台机器接入 Pivot2 的执行机体系。模型线路与控制面本机统一：都经这台机器自己的 Magpie 网关（127.0.0.1:3425）。不要单独登录 Claude Code、Codex 或 Pi（不要执行 /login，不要绑定厂商官方账号），也不要改接其它模型网关。

【接入信息】
- 控制面：{server}
- 一次性接入码：{join_code}（30 分钟内有效，只能使用一次）
- 要启用的工具类（按工具类配置；同一工具类下可以有多台执行机，不必逐台区分）：
{class_catalog}

【硬性约束】
- 所有命令都在这台远程机器上执行。
- 模型只经 Magpie 路由，模型 ID 必须与上面列出的控制面档案一致；不要自行更换模型。
- 不要把这台机器的 3425 端口暴露到机器之外（不放行防火墙、不加反向代理、不挂公网预览）。
- 不要打印任何令牌、口令或密钥的值。
- 失败就停下，把失败的那条命令与报错原文贴回来，不要绕过（不改用明文 HTTP、不跳过 sha256 校验、不手写凭据文件）。

【步骤】
1. 确认模型网关 Magpie
   已安装则直接进入第 2 步；否则用已批准的 AI 代理栈安装包（Magpie + WorkBuddy）按默认方案安装。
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
   - 守护进程存活：`systemctl --user is-active pivot2-worker` 为 active；若没有 systemd，确认 `~/.config/pivot2/worker/worker.pid` 记录的进程仍在
   - 控制面可达：`curl -fsS {server}/api/health` 有响应
   - 执行机配置 `~/.config/pivot2/worker/pivot2.toml` 的 executors 包含本次工具类，且 gateway_url 为 http://127.0.0.1:3425（不要打开或输出凭据文件）

6. 回报四件事
   worker_id；已启用的工具类与 CLI 版本；上述自检每一项的通过/失败；守护方式（systemd --user 或 nohup）。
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
