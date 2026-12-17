"""Bounded checks at the router boundary, before task headings enter the ledger."""
import re

# Match imperative clauses, not arbitrary mentions of tasks, historical lookups,
# negated instructions, or examples quoted by the user.
_QUOTED = re.compile(
    r'```.*?```|`[^`\n]*`|“[^”]*”|‘[^’]*’|「[^」]*」|『[^』]*』|"[^"\n]*"|\x27[^\x27\n]*\x27',
    re.S,
)
_REQUEST = re.compile(
    r"(?:^|[，,。；;！？!?\n])\s*(?:"
    r"(?:(?:请你?|帮我|麻烦你?|给我|另(?:外)?|同时|并|再|先|立即|直接)\s*){0,5}"
    r"(?:派单(?=$|[\s，,。；;：:]|给|去)|"
    r"(?:派发?|创建|新建|安排|下发)\s*(?:[一二三四五六七八九十两几0-9]+\s*)?"
    r"(?:个|项|条|张)?\s*(?:(?:只读|后台|调研|研究|核对|检查|新)\s*){0,3}(?:任务|工单))"
    r"(?!按钮|的(?:入口|步骤|含义|流程|意思|方法|作用)|是(?:什么|否)|怎么|在哪里|时)"
    r"|(?:please\s+)?(?:assign|create|queue|dispatch)\s+(?:(?:a|one|new|background|read-only|\d+)\s+){0,4}"
    r"(?:tasks?|jobs?)\b)",
    re.I,
)


def requested_handoff(message) -> bool:
    return bool(message and message.role == "user" and _REQUEST.search(_QUOTED.sub(" ", message.text)))


# A heading is a label for work still to do, never an assertion of its result.
# Preserve ordinary labels, including user-provided scopes like “核对已完成的订单”.
_OUTCOME = re.compile(
    r"已(?:经)?(?:经由|成功|全部|正式)?(?:核实|核对|检查|确认|验证|完成|提交|创建|派发|派给|派单|生成|发布|发送|交付|执行|处理|通过)"
    r"|(?:核实|核对|检查|验证|生成|提交|执行|处理|派单)(?:完成|成功|完毕|通过)"
    r"|(?:全部|完全)(?:一致|相符|通过|无误)"
    r"|\b(?:done|completed|verified|generated|delivered|submitted|dispatched|passed)\b",
    re.I,
)


def task_heading(title: str, goal: str, message) -> str:
    label = title.strip()
    request = message.text if message and message.role == "user" else ""
    # An isolated completion claim is not a safe label merely because the
    # user quoted it (e.g. as an example of the unwanted behaviour).
    unquoted = _QUOTED.sub("", label).replace("已完成的", "").strip()
    user_scope = label in request and unquoted and not _OUTCOME.search(unquoted)
    if label and (not _OUTCOME.search(label) or user_scope):
        return label
    # The card title also becomes task_created.summary. Do not let a blank
    # heading promote the unverified goal into that field in create_task_in_tx.
    scope = goal.strip().rstrip("。.")
    if scope and scope in request and not _OUTCOME.search(scope):
        return scope[:60]
    return "待处理任务"
