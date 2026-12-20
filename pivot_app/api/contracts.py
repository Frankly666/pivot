from __future__ import annotations
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field
from pivot_app.actions import ActionView, TaskCard
from pivot_app.model_catalog import SettingsView
from pivot_app.plugin.loader import PluginManifest
from pivot_ledger.repo_pin import KEY_PATTERN
from pivot_ledger.types import GateView, MessageView

class AttachmentRefReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    handle: str = Field(pattern=r"^att_[A-Za-z0-9_-]{32}$")


class PostMessageReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_message_id: str = Field(min_length=1, max_length=128)
    text: str = Field(default="", max_length=4000)
    task_ref: str | None = None
    project_key: str | None = Field(default=None, pattern=KEY_PATTERN)
    priority: int | None = Field(default=None, strict=True, ge=0, le=3)
    worker_model: str | None = Field(default=None, pattern=r'^(workbuddy/hy4(std|flash))?$')
    attachments: list[AttachmentRefReq] = Field(default_factory=list, max_length=4)
    channel: str = "web"
    peer_id: str | None = None


class MessageReceipt(BaseModel):
    message_id: str
    session_id: str
    client_message_id: str
    turn_id: str | None = None
    status: str
    duplicate: bool


class TurnAbortResult(BaseModel):
    aborted: bool
    status: str
    turn_id: str
    session_id: str


class ActiveTurn(BaseModel):
    turn_id: str | None = None
    status: str
    message_id: str


class AttachmentDto(BaseModel):
    handle: str
    title: str
    media_type: str
    size: int


class WorkerView(BaseModel):
    id: str
    name: str
    labels: dict[str, Any] = Field(default_factory=dict)
    capacity: int
    revoked: bool
    paused: bool
    last_seen_at: str | None = None


class PluginView(PluginManifest):
    """The manifest itself is the contract; the registry adds only the frozen archive digest."""

    executor: str
    renderer: str
    sha256: str


class EventView(BaseModel):
    gate_id: str | None = None
    job_id: str | None = None
    step_id: str | None = None
    branch_id: str | None = None
    role_label: str | None = None
    artifact_sha256: str | None = None
    equipment: list[dict[str,str]] = Field(default_factory=list)
    id: str
    kind: str
    summary: str
    actor: str
    occurred_at: str
    # Optional DiffStat fields mapped from ledger events.detail (JSONB). Absent when producer did not supply them.
    path: str | None = None
    additions: int | None = None
    deletions: int | None = None
    # Only present for an event whose producer forwarded a real `type=thinking` frame.
    # `thinking_duration_ms` is null when the provider did not report a span; no placeholder.
    thinking: str | None = None
    thinking_duration_ms: int | None = None
    # A retry may be recorded after a read-only delivery completed. This is an
    # audit fact, not a second task verdict.
    superseded: bool = False


class TaskDetail(BaseModel):
    task: TaskCard
    result_actions: list[ActionView] = Field(default_factory=list)
    events: list[EventView] = Field(default_factory=list)
    gates: list[GateView] = Field(default_factory=list)


class SnapshotView(BaseModel):
    session_id: str
    paused: bool
    active_turn: ActiveTurn | None = None
    messages: list[MessageView] = Field(default_factory=list)
    tasks: list[TaskCard] = Field(default_factory=list)
    gates: list[GateView] = Field(default_factory=list)
    preferences: dict[str, str | None] = Field(default_factory=dict)
    workers: list[WorkerView] = Field(default_factory=list)
    plugins: list[PluginView] = Field(default_factory=list)


class ResolveGateReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision_id: str = Field(min_length=1, max_length=128)
    decision: Literal["approve", "reject", "answer", "accept", "rework"]
    text: str | None = None


class PriorityReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    priority: int = Field(strict=True, ge=0, le=3)


class FollowupReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plugin: str
    goal: str
    title: str = Field(max_length=60)
    command_id: str | None = None


class UiSchemaItem(BaseModel):
    key: str
    schema_: dict[str, Any] = Field(default_factory=dict, alias="schema")


class ChannelView(BaseModel):
    name: str
    addr: str | None = None
    status: str | None = None


class SettingsDto(SettingsView):
    paused: bool
    ui_schema: list[UiSchemaItem] = Field(default_factory=list)
    channels: list[ChannelView] = Field(default_factory=list)


class SettingsReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paused: bool | None = None
    model: str | None = None
    ui_schema: dict[str, dict[str, Any]] | None = None


class WorkerPauseResult(BaseModel):
    id: str
    paused: bool
    revoked: bool
