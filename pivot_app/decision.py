"""Structured 5-way Router Decision union + strict Pydantic parser (03 §3.1)."""

from __future__ import annotations

import json
import re
from typing import Annotated, Iterable, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError


class Dispatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["dispatch"] = "dispatch"
    plugin: str
    goal: str
    title: str = Field(max_length=60)
    references: list[tuple[str,str]] = Field(default_factory=list,max_length=4)
    after_task: str | None = None
    after_tasks: list[str] = Field(default_factory=list, max_length=8)
    continue_task: str | None = None
    priority: int = Field(default=2, ge=0, le=3)


class Calculation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["calculation"]
    expression: str = Field(min_length=1, max_length=64)


class TaskStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["task_status"]
    task_id: str = Field(pattern=r"^tsk_[0-9a-f]{14}$")


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["answer"] = "answer"
    text: str
    dispatches: list[Dispatch] = Field(default_factory=list,max_length=8)
    immediate: Annotated[Calculation | TaskStatus, Field(discriminator="kind")] | None = None


class Clarify(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["clarify"] = "clarify"
    question: str


class Lookup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["lookup"] = "lookup"
    task_id: str | None = None
    operation: Literal["pause", "cancel"] | None = None
    query: str | None = None
    queries: list[str] = Field(default_factory=list, max_length=12)


class Remember(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["remember"] = "remember"
    key: str
    value: str | None = None


Decision = Annotated[Answer | Dispatch | Clarify | Lookup | Remember, Field(discriminator="kind")]
_DECISION_ADAPTER = TypeAdapter(Decision)
_DECODER = json.JSONDecoder()
_DELIMITER = re.compile(r"[{}\[\]]")
_PROSE_LABEL = re.compile(r"\{[^\W\d_]+\}")


def parse_decision(raw: str) -> Decision:
    """Decode one complete outer decision; never promote a child or pick a sibling."""
    txt = (raw or "").strip()
    end = 0
    decision = None
    while mark := _DELIMITER.search(txt, end):
        start = mark.start()
        if decision is not None or mark[0] != "{":
            raise ValueError("expected exactly one top-level decision object")
        # Legacy prose wrappers can have a non-JSON label (e.g. 备注{见下})
        # and a textual note before the decision. Never skip a malformed object.
        if label := _PROSE_LABEL.match(txt, start):
            end = label.end()
            continue
        extra_braces = txt.startswith("{{", start)
        obj, end = _DECODER.raw_decode(txt, start + int(extra_braces))
        if extra_braces:
            if not txt.startswith("}", end):
                raise ValueError("incomplete decision wrapper")
            end += 1
        if (obj.keys() == {"note"} and isinstance(obj["note"], str)
                and txt[end:].lstrip()[:1].isalpha()):
            continue
        # raw_decode consumes all nested arrays, objects and string contents.
        # Continue scanning only after the whole value to reject trailing JSON.
        decision = _DECISION_ADAPTER.validate_python(obj)
    if decision is None:
        raise json.JSONDecodeError("no JSON object in model output", txt, 0)
    return decision


def find_unknown_plugins(decision: Decision, allowed_plugins: Iterable[str]) -> list[str]:
    """Plugin names in top-level Dispatch / Answer.dispatches that are not in the allow-list."""
    allowed = set(allowed_plugins)
    dispatches = list(getattr(decision, "dispatches", None) or [])
    if isinstance(decision, Dispatch):
        dispatches.append(decision)
    return sorted({d.plugin for d in dispatches if d.plugin not in allowed})


def fallback_clarify(reason: str = "") -> Clarify:
    hint = f"（{reason[:40]}）" if reason else ""
    return Clarify(question=f"我没太理解你的意思{hint}，你是想直接查询、还是派发后台任务？")


def safe_parse_decision(raw: str) -> tuple[Decision | None, str | None]:
    try:
        return parse_decision(raw), None
    except (ValueError, ValidationError, json.JSONDecodeError) as exc:
        return None, str(exc)[:180]
