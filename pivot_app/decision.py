from __future__ import annotations

import json
import re
from typing import Annotated, Iterable, Literal

from pydantic import ConfigDict, Field, TypeAdapter, ValidationError, create_model

_CFG = ConfigDict(extra="forbid")


def _model(name: str, **fields):
    return create_model(name, __config__=_CFG, **fields)


Dispatch = _model("Dispatch", kind=(Literal["dispatch"], "dispatch"), plugin=(str, ...),
                  goal=(str, ...), title=(str, Field(max_length=60)),
                  references=(list[tuple[str, str]], Field(default_factory=list, max_length=4)),
                  after_task=(str | None, None), after_tasks=(list[str], Field(default_factory=list, max_length=8)),
                  continue_task=(str | None, None), priority=(int, Field(default=2, ge=0, le=3)),
                  executor=(str | None, None), template=(str | None, None))
Calculation = _model("Calculation", kind=(Literal["calculation"], ...), expression=(str, Field(min_length=1, max_length=64)))
TaskStatus = _model("TaskStatus", kind=(Literal["task_status"], ...), task_id=(str, Field(pattern=r"^tsk_[0-9a-f]{14}$")))
Answer = _model("Answer", kind=(Literal["answer"], "answer"), text=(str, ...),
                dispatches=(list[Dispatch], Field(default_factory=list, max_length=8)),
                immediate=(Annotated[Calculation | TaskStatus, Field(discriminator="kind")] | None, None))
Clarify = _model("Clarify", kind=(Literal["clarify"], "clarify"), question=(str, ...))
Lookup = _model("Lookup", kind=(Literal["lookup"], "lookup"), task_id=(str | None, None),
                operation=(Literal["pause", "cancel"] | None, None), query=(str | None, None),
                queries=(list[str], Field(default_factory=list, max_length=12)))
Remember = _model("Remember", kind=(Literal["remember"], "remember"), key=(str, ...), value=(str | None, None))

Decision = Annotated[Answer | Dispatch | Clarify | Lookup | Remember, Field(discriminator="kind")]
_DECISION_ADAPTER, _DECODER = TypeAdapter(Decision), json.JSONDecoder()
_DELIMITER, _PROSE_LABEL = re.compile(r"[{}\[\]]"), re.compile(r"\{[^\W\d_]+\}")


def parse_decision(raw: str) -> Decision:
    txt, end, decision = (raw or "").strip(), 0, None
    while mark := _DELIMITER.search(txt, end):
        start = mark.start()
        if decision is not None or mark[0] != "{":
            raise ValueError("expected exactly one top-level decision object")
        if label := _PROSE_LABEL.match(txt, start):
            end = label.end()
            continue
        wrapped = txt.startswith("{{", start)
        obj, end = _DECODER.raw_decode(txt, start + wrapped)
        if wrapped:
            if not txt.startswith("}", end):
                raise ValueError("incomplete decision wrapper")
            end += 1
        if obj.keys() == {"note"} and isinstance(obj["note"], str) and txt[end:].lstrip()[:1].isalpha():
            continue
        decision = _DECISION_ADAPTER.validate_python(obj)
    if decision is None:
        raise json.JSONDecodeError("no JSON object in model output", txt, 0)
    return decision


def find_unknown_plugins(decision: Decision, allowed_plugins: Iterable[str]) -> list[str]:
    allowed = set(allowed_plugins)
    rows = list(getattr(decision, "dispatches", None) or [])
    rows += [decision] if isinstance(decision, Dispatch) else []
    return sorted({row.plugin for row in rows if row.plugin not in allowed})


def fallback_clarify(reason: str = "") -> Clarify:
    hint = f"（{reason[:40]}）" if reason else ""
    return Clarify(question=f"我没太理解你的意思{hint}，你是想直接查询、还是派发后台任务？")


def safe_parse_decision(raw: str) -> tuple[Decision | None, str | None]:
    try:
        return parse_decision(raw), None
    except (ValueError, ValidationError, json.JSONDecodeError) as exc:
        return None, str(exc)[:180]
