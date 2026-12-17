"""Render an existing same-card result without writing a new task revision."""
import re

from pivot_ledger.delivery import reports, successful
from pivot_ledger.receipts import problem
from pivot_ledger.redact import RedactionError, redact_text
from pivot_ledger.release_assessment import pending_rollback_review
from pivot_ledger.requirements import job_report

# A forwarded message retains its original text, including any task mention.
# Mentions only corroborate the already-authorized card; never use one to route.
_TARGET = r"(?:@|(?:请\s*)?(?:(?:明确)?处理|对)?任务卡?\s*)?(?P<ref>tsk_[A-Za-z0-9_-]+)"
_FIELDS = re.compile(
    r"(?:不要新建任务[。，,]\s*)?(?:只回答\s*[:：]\s*)?"
    rf"(?:{_TARGET}\s*的\s*)?state\s*(?:和|与|、|,|，)\s*phase\s*(?:各?是什么)?[。？?]?"
)
_PURE = re.compile(
    rf"(?:{_TARGET}(?:\s*[:：,，]\s*|\s+))?"
    r"(?:请\s*)?(?:只改(?:排版|格式)[，,。]\s*不改(?:事实|结论)"
    r"|只改(?:本卡|原)?结论的(?:排版|格式))"
    r"(?:(?:[，,。]\s*|\s+)(?:请\s*)?(?:(?:改|排|换|分|整理)(?:成|为)|分|排)"
    r"\s*(?P<count>[\d一二三四五六七八九十两]+)\s*行)?[。！!]?"
)
# Reflow only basic prose. Markdown markers, paths and other symbols stay untouched.
_PLAIN = re.compile(r"[A-Za-z0-9０-９㐀-鿿 ，、：。！？；,.:%％]+")
_LITERAL = re.compile(
    r" {2,}|[A-Za-z0-9０-９][。！？；][A-Za-z0-9０-９]|"
    r"编号|代号|标识码|文件名|路径|字符串|字面值|精确值|原样|逐字"
)
NO_SOURCE = "这张卡目前没有可供重新排版的已验收结论，原任务未改动。"


def plain_card_input(message):
    return (message.role == "user" and message.task_id and all(
        b.get("kind") == "model" or (b.get("kind") == "task_ref" and b.get("task_id") == message.task_id)
        for b in message.blocks))


def fields_only(text, task_id):
    match = _FIELDS.fullmatch(text.strip())
    return bool(match and match["ref"] in (None, task_id))


def status_fields(state, phase):
    return redact_text(f"state={state}，phase={phase or 'legacy'}")


def request_mode(message):
    """Deliberately narrow: never infer no-op intent from part of a message."""
    if not plain_card_input(message):
        return None
    if fields_only(message.text, message.task_id):
        return "fields"
    match = _PURE.fullmatch(message.text.strip())
    if not match or match["ref"] not in (None, message.task_id):
        return None
    if not match["count"]:
        return "lines"
    # Rendering limits must not turn an explicit display request into new work.
    return "three" if match["count"] in {"三", "3", "３"} else "original"


def eligible(card):
    return bool(card and card.access == "readonly" and card.dispatch_spec)


def accepted_source(db, card):
    spec = card.dispatch_spec or {}
    if not eligible(card) or card.state != "done" or card.handled_version != card.wake_version:
        return ""
    req = spec.get("requirements", {})
    jobs = list(successful(db, card).values())
    if len(jobs) != 1 or jobs[0].envelope.get("revision", 1) != req.get("revision", 1):
        return ""
    job, = jobs
    hold_review = pending_rollback_review(card)
    if req.get("documents") or hold_review or any(a["kind"] == "report" for a in job.artifact_refs):
        registered = [a for a in reports(db, job) if a["kind"] == "report"]
        if len(registered) != 1:
            return ""
        return job_report(db, card, job, registered[0], hold_review=hold_review, require_full=True)
    # The native executor clips receipts at 180, before the wider ledger limit.
    return job.brief_result if len(job.brief_result) < 180 and not problem(job.brief_result, {}) else ""


def reply(db, card, message, mode):
    if card.session_id != message.session_id:
        return NO_SOURCE
    if mode == "fields":
        return status_fields(card.state, card.phase)
    body = accepted_source(db, card)
    if not body:
        return NO_SOURCE
    # Preserve every source character. Existing layout, marks and literals stay as-is.
    if mode == "original":
        text = "暂不能按指定行数无损排版，以下保留原文。\n\n" + body
    elif not _PLAIN.fullmatch(body) or _LITERAL.search(body):
        text = "为保留原有标记、排版和字面值，以下按原样显示。\n\n" + body
    else:
        parts = re.split(r"(?<=[。！？；])(?=.)", body)
        if mode == "three" and len(parts) != 3:
            text = "原文没有三个可直接分开的段落，以下保留原文。\n\n" + body
        else:
            text = "  \n".join(parts)
    try:
        return text if redact_text(text, field="turn.text") == text else NO_SOURCE
    except RedactionError:
        return NO_SOURCE
