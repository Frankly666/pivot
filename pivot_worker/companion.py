"""Portable text-only Worker. Ships inside the authenticated, credential-free pyz."""
from __future__ import annotations

import fcntl
import getpass
import json
import os
from pathlib import Path
import shutil
import sys
import time
import urllib.error
import urllib.request

from pivot_worker.config import WorkerConfig, runtime_labels
from pivot_worker.executors import ClaudeCodeExecutor
from pivot_worker.host import WorkerHost
from pivot_worker.procguard import install_signal_kill
from pivot_worker.protocol import WorkerHttpClient


def _prepare_root(instance: str):
    if sys.version_info < (3, 11) or sys.platform not in ("darwin", "linux") or os.geteuid() == 0:
        raise SystemExit("请使用 macOS 或 Linux 普通账号和 Python 3.11 以上版本。")
    os.umask(0o077)
    root = Path.home() / ".config" / "pivot2" / ("text-" + instance)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if root.resolve() != root or root.stat().st_uid != os.geteuid() or root.stat().st_mode & 0o077:
        raise SystemExit("请检查专用工作目录的所有者与权限。")
    lock = (root / "lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect()))
    return root, lock


def _probe_and_enroll(root: Path, server: str):
    binary = shutil.which("claude")
    adapter = ClaudeCodeExecutor(binary=binary or "")
    if not binary or adapter.probe().version == "unavailable":
        raise SystemExit("请安装 Claude Code，并检查 claude --version。")
    try:
        with urllib.request.urlopen("http://127.0.0.1:3425/v1/models", timeout=5) as result:
            models = {row["id"] for row in json.load(result)["data"]}
        supported = models.intersection({"workbuddy/hy4std", "workbuddy/hy4flash"})
        if not supported:
            raise ValueError
    except (OSError, ValueError, TypeError, KeyError):
        raise SystemExit("请在执行机上启动 Magpie，在供应商中授权 WorkBuddy 并确认模型目录。") from None
    labels = {**runtime_labels(), **{"review:" + model: True for model in supported}}
    path = root / "enrollment.json"
    if not path.exists():
        code = getpass.getpass("输入 Pivot 显示的一次性接入码（输入不显示）：").strip()
        try:
            wid, secret = WorkerHttpClient(server, timeout=8).enroll(code, "Pivot · 文本助手", runtime_labels(), 1)
        except (RuntimeError, OSError):
            raise SystemExit("未能接入。请检查本机端口或 SSH 隧道，并确认接入码没有用过或过期。") from None
        with path.open("x") as file:
            json.dump({"worker_id": wid, "secret": secret}, file)
    return adapter, labels, json.loads(path.read_text())


def run(port, instance):
    root, _lock = _prepare_root(instance)
    server = f"http://127.0.0.1:{port}"
    adapter, labels, credentials = _probe_and_enroll(root, server)
    cfg = WorkerConfig(server_url=server, **credentials, name="Pivot · 文本助手", readonly_only=True,
                       state_dir=root, capacity=1, heartbeat_interval_s=5)
    host = WorkerHost(cfg, executors={"claude-code": adapter})
    restore = install_signal_kill(host.children)
    print("正在联系 Pivot。请回到引导确认在线，保留此窗口，按 Ctrl+C 停止。", flush=True)
    try:
        while True:
            try:
                if host.executor_inventory()[0]["version"] == "unavailable":
                    raise SystemExit("Claude Code 不可用，请检查安装。")
                job = host.client.claim(1, labels, host.executor_inventory(), wait_s=5,
                                        capabilities={"readonly_only": True, "text_review_v1": True})
                if job:
                    if not job.get("text_review_v1") or job.get("references") or job.get("commands"):
                        raise SystemExit("拒绝非纯文本任务。")
                    host.execute_job({**job, "input_only_v1": True})
            except urllib.error.HTTPError as error:
                if error.code in (401, 403):
                    raise SystemExit("接入已失效，请在工作台生成新码，移走专用目录中的 enrollment.json 后重试。") from None
                time.sleep(5)
            except OSError:
                print("连接中断，请检查控制面和隧道。5 秒后重试。", flush=True)
                time.sleep(5)
    finally:
        host.kill_children()
        restore()
