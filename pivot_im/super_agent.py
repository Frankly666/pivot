"""A narrow local client for the read-only task queue. No chat or IM integration."""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import re
import sys
import unicodedata
import uuid
from datetime import datetime

from pivot_im.config import client_settings, contains_local_secret

STATES = {"queued": "已排队", "working": "进行中", "waiting": "等待处理", "done": "已完成",
          "failed": "失败", "cancelled": "已取消", "superseded": "原轮次已被替换"}
PHASES = {"planning": "规划", "dependency": "等待依赖", "queued": "排队", "working": "执行",
          "waiting": "等待", "done": "完成", "failed": "失败", "cancelled": "已取消",
          "approval": "待审批", "clarify": "待澄清", "review": "待验收", "rework": "返工",
          "retrying": "重试", "suspended": "暂停", "probe": "检查"}
ERRORS = {
    "usage": "参数无效。请运行 pivot-super-agent --help；目标仅从标准输入读取。",
    "goal": "请提供 1–4000 字的 UTF-8 只读目标，不含凭据、控制符、代码或原始对话。",
    "changed": "摘要与目标不符，未派发。请重新预览并由本人确认。",
    "config": "请检查本地专用服务端口和当前操作的独立授权。不要在命令中填写凭据。",
    "denied": "当前操作未获授权。请核对本地专用服务的权限。",
    "missing": "未查到此请求或服务版本不支持。不要自动重新派发。",
    "conflict": "当前无法处理：请求编号冲突，或调度、模板不可用。请核对原请求和主看板，不要自动换号。",
    "rejected": "服务拒绝了请求。请检查目标是否符合只读任务要求。",
    "unavailable": "本地服务暂不可用。",
    "invalid_reply": "未能验证本地服务回执。",
    "unknown": "无法确定派发结果。",
}
HTTP_ERRORS = {400: "rejected", 401: "denied", 403: "denied", 404: "missing", 409: "conflict",
               413: "rejected", 415: "rejected", 422: "rejected", 503: "unavailable"}
MAX_BYTES = 4 * 4000 + 2
MAX_REPLY = 4096


class Problem(Exception):
    """A local fixed message only. Do not print argv, the request, headers or server details."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Problem("usage")


def _parse(argv):
    parser = Parser(prog="pivot-super-agent", allow_abbrev=False,
                    description="仅按输入材料做只读分析，或按原请求编号查询。不能读文件、访问网页或收发企微。")
    parser.add_argument("--json", action="store_true", help="输出单个 JSON 对象")
    actions = parser.add_subparsers(dest="action", required=True)
    for key, label in (
        ("preview", "标准输入提供目标。离线生成一次性请求编号和目标摘要，未派发。"),
        ("dispatch", "仅本人逐字确认并同意创建只读任务后，重传相同标准输入和预览编号、摘要。"),
        ("status", "只查询指定的请求编号，不返回任务内容。"),
    ):
        sub = actions.add_parser(key, allow_abbrev=False, help=label, description=label)
        sub.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="输出单个 JSON 对象")
        if key != "preview":
            sub.add_argument("--request-id", required=True, help="预览生成的小写 UUID4")
        if key == "dispatch":
            sub.add_argument("--confirm-sha256", required=True, help="与已确认目标相同的 SHA-256")
    for flag in ("--request-id", "--confirm-sha256"):
        if sum(item.partition("=")[0] == flag for item in argv) > 1:
            raise Problem("usage")
    args = parser.parse_args(argv)
    if args.action != "preview" and not re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", args.request_id):
        raise Problem("usage")
    if args.action == "dispatch" and not re.fullmatch(r"[0-9a-f]{64}", args.confirm_sha256):
        raise Problem("usage")
    return args


def _read_goal(stream):
    try:
        raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise Problem("goal")
        goal = raw.decode("utf-8").replace("\r\n", "\n").removesuffix("\n")
    except (OSError, UnicodeError) as exc:
        raise Problem("goal") from exc
    if not goal.strip() or len(goal) > 4000:
        raise Problem("goal")
    if any(c not in "\n\t" and unicodedata.category(c) in {"Cc", "Cf"} for c in goal):
        raise Problem("goal")
    if contains_local_secret(goal) or re.search(
        r"(?im)(?:password|passwd|pwd|secret|api[_-]?key|authorization|token|cookie|otp|密码|密钥|令牌|验证码)"
        r"\s*[:=：]|\bBearer\s+\S+|-----BEGIN .*?PRIVATE KEY-----|\bsk-[\w-]{16,}"
        r"|\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bAKIA[0-9A-Z]{16}\b|<\?php|^\s*def\s+\w+\s*\("
        r"|^\s*(?:import|from)\s+[A-Za-z_][\w.]*\s+import\b|^\s*(?:[A-Z_]+\s*=\s*\S+\s*){3,}", goal
    ):
        raise Problem("goal")
    return goal


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError
    return dict(pairs)


def _validate(data, request_id, dispatch, status):
    fields = {"request_id", "task_id", "state", "phase", "updated_at", "needs_attention"}
    if dispatch:
        fields.add("duplicate")
    if not isinstance(data, dict) or set(data) != fields or data["request_id"] != request_id:
        raise ValueError
    if not re.fullmatch(r"tsk_[a-f0-9]{14}", data["task_id"]) or data["state"] not in STATES:
        raise ValueError
    if dispatch and data["duplicate"] is not (status == 200):
        raise ValueError
    phase, stamp, attention = data["phase"], data["updated_at"], data["needs_attention"]
    if data["state"] == "superseded":
        if (phase, stamp, attention) != (None, None, None):
            raise ValueError
    else:
        if not isinstance(attention, bool) or (phase is not None and phase not in PHASES):
            raise ValueError
        if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)", stamp, re.ASCII):
            raise ValueError
        if datetime.fromisoformat(stamp).tzinfo is None:
            raise ValueError
    return data


def _request(request_id: str, payload: dict | None):
    dispatch = payload is not None
    try:
        port, token = client_settings(dispatch)
    except ValueError:
        raise Problem("config") from None
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=6)
    connection.set_debuglevel(0)
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    body = None
    if dispatch:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    try:
        if dispatch:
            connection.request("POST", "/v1/dispatch", body, headers)
        else:
            connection.request("GET", f"/v1/requests/{request_id}", None, headers)
        response = connection.getresponse()
        if response.status not in ({200, 201} if dispatch else {200}):
            raise Problem(HTTP_ERRORS.get(response.status, "invalid_reply"))
        if response.getheader("Content-Type", "").split(";")[0].strip().lower() != "application/json":
            raise ValueError
        raw = response.read(MAX_REPLY + 1)
        if len(raw) > MAX_REPLY or response.length not in (None, 0):
            raise ValueError
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        return _validate(data, request_id, dispatch, response.status)
    except (http.client.HTTPException, OSError, KeyboardInterrupt):
        raise Problem("unavailable") from None
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise Problem("invalid_reply") from None
    finally:
        connection.close()


def _run(args, stdin):
    if args.action == "status":
        return _request(args.request_id, None)
    goal = _read_goal(stdin)
    digest = hashlib.sha256(goal.encode("utf-8")).hexdigest()
    if args.action == "preview":
        return {"request_id": str(uuid.uuid4()), "confirm_sha256": digest, "characters": len(goal),
                "scope": "readonly", "submitted": False}
    if args.confirm_sha256 != digest:
        raise Problem("changed")
    payload = {"request_id": args.request_id, "goal": goal, "confirm_sha256": digest}
    return _request(args.request_id, payload)


def _display(data):
    if "error" in data:
        return data["message"] + (f"\n请求编号：{data['request_id']}" if "request_id" in data else "")
    if "submitted" in data:
        return (f"离线预览 · 只读调研 · {data['characters']} 字 · 未派发\n"
                f"请求编号：{data['request_id']}\n目标摘要 SHA-256：{data['confirm_sha256']}\n"
                "请核对原文和范围，获得本人明确同意后才可提交。")
    prefix = ""
    if "duplicate" in data:
        prefix = "原请求已受理，未重复创建。 " if data["duplicate"] else "任务已创建。 "
    label = STATES[data["state"]]
    phase = PHASES.get(data["phase"])
    if data["phase"] == "waiting" and data["state"] in {"queued", "working"}:
        label, phase = "待领取", None
    detail = f" · {phase}" if phase and phase != label else ""
    reminder = " · 请在主看板处理" if data["needs_attention"] else ""
    stamp = f"\n更新时间：{data['updated_at']}" if data["updated_at"] else ""
    return f"{prefix}{label}{detail}{reminder}\n请求编号：{data['request_id']}\n任务：{data['task_id']}{stamp}"


def main(argv=None, *, stdin=None, stdout=None, stderr=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    machine = "--json" in argv
    args = None
    result = 0
    try:
        args = _parse(argv)
        data = _run(args, stdin if stdin is not None else sys.stdin.buffer)
    except Problem as exc:
        key = exc.args[0]
        data = {"error": key, "message": ERRORS[key]}
        result = 2 if key in ("usage", "goal", "changed", "config") else 1
        if args and args.action == "dispatch" and key in ("invalid_reply", "unavailable"):
            data = {"error": "unknown", "request_id": args.request_id,
                    "message": ERRORS["unknown"] + "请先按原请求编号查询。不要自动重发或更换编号。"}
    target = (stderr or sys.stderr) if result and not machine else (stdout or sys.stdout)
    print(json.dumps(data, ensure_ascii=False) if machine else _display(data), file=target)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
