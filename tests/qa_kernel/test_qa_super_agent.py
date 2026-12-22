"""G/H: 55 natural-language Super Agent tasks, orchestration + model/executor routing."""
from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import select

from pivot_ledger import Ledger, TaskSpec, schema as S
from pivot_app.decision import Answer, Dispatch
from pivot_app.routing import check_plan
from pivot_app.turns import resolve_worker_model

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "pivot_im" / "super_agent.py"
PYTHON = str(ROOT / ".venv" / "bin" / "python")


def cli(*args, text=""):
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(ROOT)}
    return subprocess.run([PYTHON, "-I", str(CLI), *args], input=text.encode(),
                          capture_output=True, env=env, timeout=15)

TASKS = [
    "帮我查一下上周的库存报表", "只做只读分析，不要修改文件", "对比 A 和 B 两个方案的差异",
    "核对这张卡的最新状态", "总结刚才那份报告的结论", "把三个来源的数据合并成一份总报告",
    "查看任务 tsk_1 的详情", "先查 A 再查 B，最后汇总", "只回答，不要派单",
    "继续上一张卡的核查", "取消第一张卡", "暂停第二张卡", "这个请求需要澄清",
    "用主脑模型回答", "换工作机模型再跑一次", "检查执行器是否在线",
    "列出已连接的 Worker", "只查不改，给出证据", "把两份报告合并交付",
    "先做依赖检查再执行", "分析日志中的异常", "核对事件顺序", "检查数据库不变量",
    "验证回执是否重复", "确认租约是否过期", "查看门禁是否超时", "核对审批参数",
    "检查能力标签匹配", "验证 SQL JSONB 预过滤", "检查 readonly_only 生效",
    "核对工作树仓库 pin", "确认外部副作用是否需要核对", "重试前先核对原作业",
    "停止当前回合", "恢复被暂停的调度", "继续被中断的任务", "检查重复派单",
    "核对模型路由优先级", "确认执行器 profile 生效", "检查 SSE 事件顺序",
    "验证快照是否包含最新消息", "检查会话所有权", "核对 IM 渠道回复",
    "检查交付材料是否通过核对", "确认 terminal 回执落盘", "核对崩溃恢复",
    "检查心跳拒绝信号", "验证审计拒绝原因", "核对审批 gate 生命周期",
    "检查 Daily 配置提议状态", "确认发布输入清单", "核对回滚槽位",
    "检查 Mac 本地安装路径", "确认 CVM 部署入口", "核对权限档 allowed_access",
    "验证并发申领不重复", "核对任务永久卡住的情况", "检查资源占用",
]
assert len(TASKS) >= 50


@pytest.mark.parametrize("text", TASKS)
def test_super_agent_preview_offline_deterministic(text):
    """Offline preview: deterministic one-time request id and SHA-256, never dispatches."""
    first = cli("preview", "--json", text=text)
    second = cli("preview", "--json", text=text)
    assert first.returncode == 0, first.stderr.decode()
    a, b = json.loads(first.stdout), json.loads(second.stdout)
    assert a["submitted"] is b["submitted"] is False and a["scope"] == "readonly"
    assert a["confirm_sha256"] == b["confirm_sha256"]
    assert a["request_id"] != b["request_id"]
    assert hashlib.sha256(text.encode()).hexdigest() == a["confirm_sha256"]


@pytest.mark.parametrize("text", TASKS[:10])
def test_super_agent_dispatch_requires_explicit_confirmation(text):
    """No dispatch without the exact preview hash; no network access in offline mode."""
    preview = cli("preview", "--json", text=text)
    info = json.loads(preview.stdout)
    wrong = cli("dispatch", "--json", "--request-id", info["request_id"],
                "--confirm-sha256", "0" * 64, text=text)
    assert wrong.returncode != 0
    assert "changed" in wrong.stdout.decode() or wrong.returncode == 1


@pytest.mark.parametrize("text", TASKS)
def test_orchestration_plan_is_wellformed_for_natural_language(text):
    """check_plan accepts single dispatches and rejects only exact duplicates."""
    from pivot_app.decision import Answer
    row = Dispatch(plugin="research", title="核对", goal=text)
    assert check_plan(Answer(kind="answer", text="", dispatches=[row]), text) is None
    assert check_plan(Answer(kind="answer", text="", dispatches=[row, row.model_copy()]), text) is not None


@pytest.mark.parametrize("requested,preferred,profile,expected", [
    (None, None, None, "plugin/model"), (None, "workbuddy/hy4std", None, "workbuddy/hy4std"),
    ("workbuddy/hy4flash", "workbuddy/hy4std", None, "workbuddy/hy4flash"),
    ("", "workbuddy/hy4std", "workbuddy/hy4flash", "workbuddy/hy4flash"),
    (None, "invalid-id", None, "plugin/model"),
])
def test_model_routing_precedence(qa_database, requested, preferred, profile, expected):
    ledger = Ledger(qa_database)
    try:
        if preferred:
            ledger.upsert_setting("preference", "model.worker", {"value": preferred})
        if profile:
            ledger.upsert_setting("executor", "claude-code", {"model": profile})
        actual = resolve_worker_model(ledger, "claude-code", "plugin/model", requested=requested)
        assert actual == expected
    finally:
        ledger.dispose()


@pytest.mark.parametrize("executor", ["claude-code", "codex", "pi", "cursor"])
def test_executor_profile_lookup_is_explicit(qa_database, executor):
    ledger = Ledger(qa_database)
    try:
        assert resolve_worker_model(ledger, executor, "plugin/model", requested="") == "plugin/model"
        ledger.upsert_setting("executor", executor, {"model": "workbuddy/hy4std"})
        assert resolve_worker_model(ledger, executor, "plugin/model", requested="") == "workbuddy/hy4std"
    finally:
        ledger.dispose()
