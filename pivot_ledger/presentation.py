import re
from pivot_ledger.delivery import reports, successful
from pivot_ledger.receipts import problem
from pivot_ledger.redact import RedactionError, redact_text
from pivot_ledger.release_assessment import pending_rollback_review
from pivot_ledger.requirements import job_report

_TARGET = r"(?:@|(?:请\s*)?(?:(?:明确)?处理|对)?任务卡?\s*)?(?P<ref>tsk_[A-Za-z0-9_-]+)"
_FIELDS = re.compile(
    r"(?:不要新建任务[。，,]\s*)?(?:只回答\s*[:：]\s*)?(?:" + _TARGET
    + r"\s*的\s*)?state\s*(?:和|与|、|,|，)\s*phase\s*(?:各?是什么)?[。？?]?"
)
_PURE = re.compile(
    rf"(?:{_TARGET}(?:\s*[:：,，]\s*|\s+))?(?:请\s*)?(?:只改(?:排版|格式)[，,。]\s*不改(?:事实|结论)|"
    r"只改(?:本卡|原)?结论的(?:排版|格式))(?:(?:[，,。]\s*|\s+)(?:请\s*)?"
    r"(?:(?:改|排|换|分|整理)(?:成|为)|分|排)\s*(?P<count>[\d一二三四五六七八九十两]+)\s*行)?[。！!]?"
)
_PLAIN = re.compile(r"[A-Za-z0-9０-９㐀-鿿 ，、：。！？；,.:%％]+")
_LITERAL = re.compile(
    r" {2,}|[A-Za-z0-9０-９][。！？；][A-Za-z0-9０-９]|编号|代号|标识码|文件名|路径|"
    r"字符串|字面值|精确值|原样|逐字"
)
NO_SOURCE = "这张卡目前没有可供重新排版的已验收结论，原任务未改动。"
status_fields = lambda state, phase: redact_text(f"state={state}，phase={phase or 'legacy'}")
eligible = lambda card: bool(card and card.access == "readonly" and card.dispatch_spec)


def plain_card_input(message):
    return message.role == "user" and message.task_id and all(
        b.get("kind") == "model" or (b.get("kind") == "task_ref" and b.get("task_id") == message.task_id)
        for b in message.blocks)


def fields_only(text, task_id):
    return bool((match := _FIELDS.fullmatch(text.strip())) and match["ref"] in (None, task_id))


def request_mode(message):
    if not plain_card_input(message):
        return None
    match = _PURE.fullmatch(message.text.strip())
    valid = match and match["ref"] in (None, message.task_id)
    return ("fields" if fields_only(message.text, message.task_id) else
            ("lines" if not match["count"] else "three" if match["count"] in {"三", "3", "３"} else "original")
            if valid else None)


def accepted_source(db, card):
    spec = card.dispatch_spec or {}
    if not (card and card.access == "readonly" and card.dispatch_spec) or card.state != "done" or card.handled_version != card.wake_version:
        return ""
    req, jobs = spec.get("requirements", {}), list(successful(db, card).values())
    if len(jobs) != 1 or jobs[0].envelope.get("revision", 1) != req.get("revision", 1):
        return ""
    job, hold = jobs[0], pending_rollback_review(card)
    registered = [a for a in reports(db, job) if a["kind"] == "report"]
    report = (job_report(db, card, job, registered[0], hold_review=hold, require_full=True)
              if len(registered) == 1 else "")
    return (report if req.get("documents") or hold or any(a["kind"] == "report" for a in job.artifact_refs)
            else job.brief_result if len(job.brief_result) < 180 and not problem(job.brief_result, {}) else "")


def reply(db, card, message, mode):
    if card.session_id != message.session_id:
        return NO_SOURCE
    body = "" if mode == "fields" else accepted_source(db, card)
    if not body:
        return redact_text(f"state={card.state}，phase={card.phase or 'legacy'}") if mode == "fields" else NO_SOURCE
    parts = re.split(r"(?<=[。！？；])(?=.)", body)
    text = ("暂不能按指定行数无损排版，以下保留原文。\n\n" + body if mode == "original" else
            "为保留原有标记、排版和字面值，以下按原样显示。\n\n" + body
            if not _PLAIN.fullmatch(body) or _LITERAL.search(body) else
            "原文没有三个可直接分开的段落，以下保留原文。\n\n" + body
            if mode == "three" and len(parts) != 3 else "  \n".join(parts))
    try:
        return text if redact_text(text, field="turn.text") == text else NO_SOURCE
    except RedactionError:
        return NO_SOURCE
