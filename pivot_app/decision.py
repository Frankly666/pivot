"""Structured 5-way Router Decision union + strict Pydantic parser (03 §3.1)."""

from __future__ import annotations

import json
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError


class Dispatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["dispatch"] = "dispatch"
    plugin: str
    goal: str
    title: str = Field(max_length=60)
    after_task: str | None = None
    continue_task: str | None = None
    priority: int = Field(default=2, ge=0, le=3)


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["answer"] = "answer"
    text: str
    dispatches: list[Dispatch] = Field(default_factory=list)


class Clarify(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["clarify"] = "clarify"
    question: str


class Lookup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["lookup"] = "lookup"
    task_id: str | None = None
    query: str | None = None


class Remember(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["remember"] = "remember"
    key: str
    value: str | None = None


Decision = Annotated[Answer | Dispatch | Clarify | Lookup | Remember, Field(discriminator="kind")]
_DECISION_ADAPTER = TypeAdapter(Decision)
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)


def parse_decision(raw: str) -> Decision:
    txt = (raw or "").strip()
    m = _JSON_FENCE_RE.search(txt)
    if m:
        txt = m.group(1)
    elif not txt.startswith("{"):
        start, end = txt.find("{"), txt.rfind("}")
        if start != -1 and end > start:
            txt = txt[start : end + 1]
    data = json.loads(txt)
    return _DECISION_ADAPTER.validate_python(data)


def fallback_clarify(reason: str = "") -> Clarify:
    hint = f"（{reason[:40]}）" if reason else ""
    return Clarify(question=f"我没太理解你的意思{hint}，你是想直接查询、还是派发后台任务？")


def safe_parse_decision(raw: str) -> tuple[Decision | None, str | None]:
    try:
        return parse_decision(raw), None
    except (ValueError, ValidationError, json.JSONDecodeError) as exc:
        return None, str(exc)[:180]
