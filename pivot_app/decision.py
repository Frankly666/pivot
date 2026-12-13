"""Structured 5-way Router Decision union + strict Pydantic parser (03 §3.1)."""

from __future__ import annotations

import json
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


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["answer"] = "answer"
    text: str
    dispatches: list[Dispatch] = Field(default_factory=list,max_length=8)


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


def _decoded_objects(raw: str) -> list[dict]:
    """Balanced-JSON scan: every `{...}` that decodes to an object, in text order."""
    txt = (raw or "").strip()
    found: list[dict] = []
    for i, ch in enumerate(txt):
        if ch != "{":
            continue
        try:
            obj, _end = _DECODER.raw_decode(txt[i:])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            found.append(obj)
    return found


def parse_decision(raw: str) -> Decision:
    """Strict validation over the first Decision-shaped object; prose/braces/fences tolerated."""
    objects = _decoded_objects(raw)
    if not objects:
        raise json.JSONDecodeError("no JSON object in model output", (raw or "").strip(), 0)
    first_error: ValidationError | None = None
    for obj in objects:
        try:
            return _DECISION_ADAPTER.validate_python(obj)
        except ValidationError as exc:
            first_error = first_error or exc
    raise first_error  # type: ignore[misc]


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
