"""Card action protocol v1: actions are derived on every read, never stored (ADR-0004)."""

from __future__ import annotations

import re
from typing import Any, Iterable, Literal, Mapping

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pivot_app.plugin import LoadedPlugin, PluginRegistry
from pivot_app.turns import plugin_task_spec
from pivot_ledger.redact import redact_text
from pivot_app.sse import EventBus
from pivot_ledger import Ledger, TaskSpec, schema as S
from pivot_ledger.repo_pin import valid_pin
from pivot_ledger.types import TERMINAL_TASK_STATES, ArtifactItem, GateResolution, TaskView
from pivot_ledger.views import event_reasoning_fields, gate_to_view, task_to_view

ACTION_SCOPES = {"cancel": "cancel_task", "gate": "resolve_gate", "followup": "create_task"}
_GATE_ACTIONS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "approval": (("approve", "批准", "primary"), ("reject", "拒绝", "danger")),
    "review": (("accept", "采纳", "primary"), ("rework", "返工", "default")),
    "clarify": (("answer", "回答", "primary"),),
}
_TEXT_INPUT = {"rework": "说明要改什么", "answer": "填写你的回答"}
_TEMPLATE = re.compile(r"\{(goal|result)\}")


def _task_repo_pin(ledger: Ledger, task: S.Task | TaskView) -> dict[str, str] | None:
    if task.repo is None:
        return None
    with ledger.readonly() as db:
        job = db.scalars(select(S.Job).where(S.Job.task_id == task.id).order_by(S.Job.created_at.desc())).first()
    pin = (job.envelope or {}).get("repo") if job is not None else None
    return pin if valid_pin(pin) and pin["key"] == task.repo else None


def followup_spec(ledger: Ledger, parent: S.Task | TaskView, plugin: LoadedPlugin, title: str, goal: str) -> TaskSpec:
    # Only the parent job can supply a frozen repository pin.
    pin = _task_repo_pin(ledger, parent) if plugin.manifest.access == "worktree" else None
    return plugin_task_spec(plugin, ledger, title=title, goal=goal, session_id=parent.session_id,
                            after_task=parent.id, repo=parent.repo if pin else None, repo_pin=pin)


class ActionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    placeholder: str
    required: bool = False


class ActionView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    kind: Literal["link", "command", "followup"]
    label: str
    tone: Literal["primary", "default", "danger"] = "default"
    input: ActionInput | None = Field(default=None, exclude_if=lambda v: v is None)
    confirm: str | None = Field(default=None, exclude_if=lambda v: v is None)
    href: str | None = Field(default=None, exclude_if=lambda v: v is None)


class TaskCard(TaskView):
    artifacts: list[ArtifactItem] = Field(default_factory=list)
    actions: list[ActionView] = Field(default_factory=list)


class ActionReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: str = Field(min_length=1, max_length=96)
    text: str | None = None


class ActionResult(BaseModel):
    task: TaskCard
    created_task: TaskCard | None = Field(default=None, exclude_if=lambda v: v is None)


class GateResolutionCard(GateResolution):
    task: TaskCard | None = None

def _as_dict(task: TaskView | dict[str, Any]) -> dict[str, Any]:
    return task if isinstance(task, dict) else task.model_dump(mode="json")


def render_goal(template: str, task: TaskView | dict[str, Any]) -> str:
    """Substitute only {goal} and {result}, in one pass; any other brace text stays literal."""
    data = _as_dict(task)
    values = {"goal": str(data["goal"] or ""), "result": str(data["latest_result"] or "")}
    return _TEMPLATE.sub(lambda m: values[m.group(1)], template)


def _gate_actions(gate: dict[str, Any]) -> list[ActionView]:
    out = []
    for decision, label, tone in _GATE_ACTIONS.get(gate["kind"], ()):
        placeholder = _TEXT_INPUT.get(decision)
        out.append(ActionView(id=f"gate:{gate['id']}:{decision}", kind="command", label=label, tone=tone,
                              input=ActionInput(placeholder=placeholder, required=True) if placeholder else None))
    return out


def derive_actions(task: dict[str, Any], open_gates: Iterable[dict[str, Any]], plugins: PluginRegistry | None) -> list[ActionView]:
    """Pure: cancel, then open gates, then plugin followups, then artifact links (ADR-0004 §2)."""
    out = []
    if task["state"] not in TERMINAL_TASK_STATES:
        out.append(ActionView(id="cancel", kind="command", label="中断", tone="danger", confirm="确定中断这个任务？已产生的中间结果不会保留。"))
    for gate in open_gates:
        if gate["state"] == "open" and gate["task_id"] == task["id"]:
            out.extend(_gate_actions(gate))
    loaded = plugins.get(task["plugin"]) if plugins is not None else None
    for index, spec in enumerate(getattr(getattr(loaded, "manifest", None), "followups", ())):
        if task["state"] in spec.on and plugins is not None and plugins.get(spec.plugin) is not None:
            out.append(ActionView(id=f"followup:{index}", kind="followup", label=spec.label))
    for artifact in task["artifacts"] or ():
        sha = artifact.get("sha256")
        if sha:
            out.append(ActionView(id=f"link:{sha[:12]}", kind="link", label=artifact.get("title") or artifact.get("kind") or "产物", href=f"/api/v1/user/artifacts/{sha}"))
    return out


def publish_task(bus: EventBus, task: TaskView | dict[str, Any], open_gates: Iterable[dict[str, Any]] = (), channel: str = "web") -> TaskCard:
    """The only place that publishes an SSE `task` event, and it always carries `actions`."""
    projector = getattr(bus, "projector", None)
    data = _as_dict(task)
    card = projector.card(data, open_gates) if projector is not None else TaskCard(**{**data, "actions": derive_actions(data, open_gates, None)})
    bus.publish("task", {"task": card.model_dump(mode="json")}, session_id=card.session_id, channel=channel)
    return card


def publish_reasoning(bus: EventBus, task_id: str, session_id: str, channel: str = "web") -> None:
    """Publish only this task's *new* real reasoning events as `message` SSE frames.

    A worker's CLI `type=thinking` frame reaches the ledger as a `progress` event whose
    `detail` carries `kind=reasoning`/`text`/`duration_ms`. The reader-side dialog needs
    a `MessageDto`-shaped row, so each such event is projected to a message with
    `role=reasoning` and one `thinking` block. Cursors are kept in the SSE bus history:
    one `message` frame per (cursor, event), never a seventh SSE type, never a new route.
    Events with no thinking are skipped; no placeholder or answer-text reuse.
    """
    ledger: Ledger | None = getattr(bus, "reasoning_ledger", None)
    if ledger is None:
        return
    with ledger.readonly() as db:
        rows = db.scalars(
            select(S.Event).where(S.Event.task_id == task_id).order_by(S.Event.ingested_at)
        ).all()
    for row in rows:
        detail = row.detail if isinstance(row.detail, dict) else {}
        fields = event_reasoning_fields(detail)
        if not fields["thinking"]:
            continue
        key = (task_id, row.id)
        seen: set[tuple[str, str]] = getattr(bus, "reasoning_published", set())
        if key in seen:
            continue
        block: dict[str, Any] = {"kind": "reasoning", "text": fields["thinking"]}
        if fields["thinking_duration_ms"] is not None:
            block["duration_ms"] = fields["thinking_duration_ms"]
        message = {
            "id": row.id,
            "session_id": session_id,
            "channel": channel,
            "client_message_id": row.id,
            "role": "reasoning",
            "text": fields["thinking"],
            "blocks": [block],
            "status": "done",
            "turn_id": None,
            "task_id": task_id,
            "created_at": row.occurred_at.isoformat(),
        }
        bus.publish("message", {"message": message}, session_id=session_id, channel=channel)
        seen.add(key)
        bus.reasoning_published = seen


class ActionProjector:
    """The single exit for outbound task views: nothing leaves without `actions` (ADR-0004 §4)."""

    def __init__(self, ledger: Ledger, plugins: PluginRegistry) -> None:
        self._ledger, self._plugins = ledger, plugins

    def card(self, task: TaskView | dict[str, Any], open_gates: Iterable[dict[str, Any]] = ()) -> TaskCard:
        data = _as_dict(task)
        return TaskCard(**{**data, "actions": derive_actions(data, open_gates, self._plugins)})

    def cards(self, db: Session, tasks: Iterable[TaskView | dict[str, Any]]) -> list[TaskCard]:
        items = [_as_dict(t) for t in tasks]
        rows = db.scalars(select(S.Gate).where(S.Gate.state == "open", S.Gate.task_id.in_([t["id"] for t in items])).order_by(S.Gate.created_at, S.Gate.id)).all() if items else []
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            grouped.setdefault(row.task_id, []).append(gate_to_view(row).model_dump(mode="json"))
        return [self.card(t, grouped.get(t["id"], [])) for t in items]

    def load(self, db: Session, task_id: str, session_id: str | None = None) -> TaskCard | None:
        row = db.get(S.Task, task_id)
        if row is None or (session_id is not None and row.session_id != session_id):
            return None
        return self.cards(db, [task_to_view(row)])[0]

    def replay(self, db: Session, action_id: str, command_id: str, task_id: str) -> tuple[bool, dict[str, Any] | None]:
        """(command_id already recorded anywhere, its result when the record is this action's own target).

        The ledger keys idempotency per scope, so a client that reuses one command_id across kinds would
        otherwise slip through; here the key is global and a mismatch is refused instead of executed.
        """
        kind, _, rest = action_id.partition(":")
        scope = ACTION_SCOPES.get(kind)
        if scope is None:
            return False, None
        rows = [db.get(S.Idempotency, (name, command_id)) for name in {*ACTION_SCOPES.values(), "result_action"}]
        row = db.get(S.Idempotency, (scope, command_id))
        if not any(rows):
            return False, None
        if row is None:
            return True, None
        cached, gate = dict(row.result), dict(row.result).get("gate") or {}
        if kind != "gate":
            return True, cached if cached.get({"cancel": "id", "followup": "after_task_id"}[kind]) == task_id else None
        gate_id, _, decision = rest.rpartition(":")
        return True, cached if gate.get("id") == gate_id and (gate.get("payload") or {}).get("decision") == decision else None

    def publish(self, bus: EventBus, task_id: str, channel: str = "web", *, gates: bool = False) -> TaskCard | None:
        with self._ledger.readonly() as db:
            row = db.get(S.Task, task_id)
            if row is None:
                return None
            task = task_to_view(row)
            stmt = select(S.Gate).where(S.Gate.task_id == task_id, S.Gate.state == "open")
            open_gates = [gate_to_view(g).model_dump(mode="json") for g in
                          db.scalars(stmt.order_by(S.Gate.created_at, S.Gate.id)).all()]
        card = publish_task(bus, task, open_gates, channel)
        if gates:
            for gate in open_gates:
                bus.publish("gate", {"gate": gate}, session_id=card.session_id, channel=channel)
        return card


def resolve_gate_action(projector: ActionProjector, bus: EventBus, ledger: Ledger, decision_id: str, gate_id: str, decision: str, text: str | None, session_id: str | None, *, project_pins: Mapping[str, str] | None = None) -> GateResolutionCard:
    """Shared by the legacy resolve route and the generic action route; publishes gate, then the fresh card."""
    res = ledger.resolve_gate(decision_id, gate_id, "user", decision, text, session_id, project_pins=project_pins)  # type: ignore[arg-type]
    bus.publish("gate", {"gate": res.gate.model_dump(mode="json")}, session_id=res.gate.session_id, channel="web")
    # A session clarify answer becomes a conversational turn: publish its receipt like post_message does.
    answer = ledger.clarify_answer_message(res.gate.id, res.gate.session_id) if res.turn else None
    if answer is not None:
        bus.publish("message", {"message": answer}, session_id=res.gate.session_id, channel=answer["channel"])
    return GateResolutionCard(gate=res.gate, task=projector.publish(bus, res.task.id, gates=True) if res.task is not None else None, status=res.status, turn=res.turn)


def _execute(projector: ActionProjector, bus: EventBus, ledger: Ledger, plugins: PluginRegistry, card: TaskCard, action_id: str, req: ActionReq, session_id: str) -> str | None:
    """Run one validated action; returns the created task id for a followup."""
    kind, _, rest = action_id.partition(":")
    if kind == "cancel":
        ledger.cancel_task(req.command_id, card.id, "user", session_id)
        projector.publish(bus, card.id)
        return None
    if kind == "gate":
        gate_id, _, decision = rest.rpartition(":")
        resolve_gate_action(projector, bus, ledger, req.command_id, gate_id, decision, req.text, session_id)
        return None
    specs = getattr(getattr(plugins.get(card.plugin), "manifest", None), "followups", ())
    spec = specs[int(rest)] if rest.isdigit() and int(rest) < len(specs) else None
    target = plugins.get(spec.plugin) if spec is not None else None
    if target is None:
        raise HTTPException(status_code=409, detail="按钮已过期，请刷新")
    child = followup_spec(ledger, card, target, spec.label, render_goal(spec.goal or spec.label, card))
    created = ledger.create_task(req.command_id, child, require_repo_pin=True)
    projector.publish(bus, created.id, gates=True)
    return created.id


def run_action(projector: ActionProjector, bus: EventBus, ledger: Ledger, plugins: PluginRegistry, task_id: str, action_id: str, req: ActionReq, session_id: str) -> ActionResult:
    """Validate against freshly derived actions, then execute; command_id makes a replay a no-op (ADR-0004 §5)."""
    with ledger.readonly() as db:
        card = projector.load(db, task_id, session_id)
        if card is None:
            raise HTTPException(status_code=404, detail="任务不存在或无权操作。")
        action = next((a for a in card.actions if a.id == action_id), None)
        seen, cached = projector.replay(db, action_id, req.command_id, task_id)
    if cached is not None and action_id.startswith("gate:"):
        original = cached["gate"].get("payload") or {}
        if original.get("text") != (redact_text(req.text, field="gate.text") if req.text else None):
            raise HTTPException(status_code=409, detail="该操作编号已用于不同的回答。")
    if seen and cached is None:
        raise HTTPException(status_code=409, detail="该 command_id 已用于其它动作。")
    created_id = cached["id"] if cached is not None and action_id.startswith("followup:") else None
    if not seen:
        if action is None:
            raise HTTPException(status_code=409, detail="按钮已过期，请刷新")
        if action.kind == "link":
            raise HTTPException(status_code=422, detail="链接动作由前端自行打开。")
        if action.input is not None and action.input.required and not (req.text or "").strip():
            raise HTTPException(status_code=422, detail="该动作需要填写内容。")
        created_id = _execute(projector, bus, ledger, plugins, card, action_id, req, session_id)
    with ledger.readonly() as db:
        return ActionResult(task=projector.load(db, task_id), created_task=projector.load(db, created_id) if created_id else None)


def bind(bus: EventBus, ledger: Ledger, plugins: PluginRegistry) -> ActionProjector:
    """Routers share one bus with the turn runner; attach the projector once so turn publications can reach it."""
    projector = getattr(bus, "projector", None)
    if projector is None:
        projector = bus.projector = ActionProjector(ledger, plugins)
    bus.reasoning_ledger = ledger
    if not hasattr(bus, "reasoning_published"):
        bus.reasoning_published = set()
    return projector
