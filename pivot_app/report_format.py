"""Read-only presentation of a verified card report, never a new dispatch."""
from __future__ import annotations

import hashlib
import re

from pivot_app.message_input import handles_from_message
from pivot_app.settings import AppSettings
from pivot_app.turns import target_from_blocks
from pivot_ledger.delivery import accepted_report
from pivot_ledger.redact import MAX_TEXT_CHARS, RedactionError, redact_text
from pivot_ledger.turn_commit import TurnCommit

_TASK = re.compile(r"tsk_[a-zA-Z0-9_-]+")
_LINES = re.compile(r"(?:换|改|排|分|整理|显示|列)(?:成|为)?(?:三|3)行")
_PURE = re.compile(
    r"请?(?:(?:针对|对|给|把|将)?(?:任务卡?|卡)?@(?:的)?(?:任务卡?|卡)?)?"
    r"(?:请)?(?:(?:把|将)?(?:原报告|原文|原事实|原三句|报告正文|上次交付))?"
    r"(?:只改格式|只改排版|仅改格式|纯排版|不改事实|不改变事实|保留原文|只改换行)*"
    + _LINES.pattern + r"(?:不改事实|不改变事实|保留原文|只改格式)*"
    r"(?:保留(?:原有)?(?:数字|代码|引号|括号|链接|字面值|URL)(?:[和及、]?(?:数字|代码|引号|括号|链接|字面值|URL))*)?"
)
_INPUT = re.compile(r"^(?:原始输入|原始事实|原文|事实)[：:]\s*")
_NOTES = re.compile(r"^(?:结论|结论说明|说明|依据)[：:]")


def _three_lines(text: str) -> str | None:
    """Allow only explicit boundaries, not a guess from punctuation in a URL or quote."""
    rows = [row.strip() for row in text.splitlines() if row.strip()]
    if rows and _INPUT.match(rows[0]):
        rows[0] = _INPUT.sub("", rows[0], count=1)
        if not rows[0]:
            rows.pop(0)
        if rows and _NOTES.match(rows[-1]):
            rows.pop()
    if len(rows) == 1 and rows[0].count("／") == 2:
        rows = [part.strip() for part in rows[0].split("／")]
        if any(part.count('"') % 2 or part.count("`") % 2 or part.count("“") != part.count("”")
               or part.count("（") != part.count("）") or part.count("(") != part.count(")") for part in rows):
            return None
    if len(rows) != 3 or any(not row or _INPUT.match(row) or _NOTES.match(row) for row in rows):
        return None
    result = "\n".join(rows)
    return result if redact_text(result) == result else None


def format_plan(db, message, settings: AppSettings, turn_id: str, owner: str, attempt: int) -> TurnCommit | None:
    text = message.text
    if not _LINES.search(text):
        return None
    selected = target_from_blocks(message.blocks)
    named = _TASK.findall(text)
    compact = re.sub(r"[\s，。,:：；;！!]+", "", _TASK.sub("@", text))
    if not _PURE.fullmatch(compact):
        # Never send a mixed or ambiguous follow-up through the dispatch path.
        if selected or named or _LINES.match(compact.removeprefix("请")):
            return TurnCommit(turn_id, owner, attempt, "请把排版要求单独发送。如需更改事实，请提供新依据。未改写或派工。")
        return None
    targets = set(named) | ({selected} if selected else set())
    if len(targets) != 1 or handles_from_message(message):
        return TurnCommit(turn_id, owner, attempt, "请明确指定一张任务卡，或在该卡内继续；新附件请单独提交。")
    ref = accepted_report(db, targets.pop(), message.session_id)
    if ref and re.fullmatch("[a-f0-9]{64}", ref["sha256"]) and 0 < ref["size"] <= 4 * MAX_TEXT_CHARS:
        path = (settings.artifacts_dir or settings.root_dir / ".artifacts" / "blobs") / ref["sha256"]
        try:
            if path.is_file() and not path.is_symlink():
                with path.open("rb") as stream:
                    data = stream.read(ref["size"] + 1)
                if len(data) == ref["size"] and hashlib.sha256(data).hexdigest() == ref["sha256"]:
                    reply = _three_lines(data.decode("utf-8"))
                    if reply:
                        return TurnCommit(turn_id, owner, attempt, reply, report_ref=ref)
        except (OSError, UnicodeDecodeError, RedactionError):
            pass
    return TurnCommit(turn_id, owner, attempt, "无法从本卡当前已验收的报告确认三行原文。请指定原文，未改写或重派。")
