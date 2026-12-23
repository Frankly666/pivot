"""Static prompt and bootstrap script templates for worker onboarding."""

from __future__ import annotations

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
