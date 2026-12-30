"""Contract types, DTOs, constants, and canonical helpers for pivot_ledger."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Access = Literal["readonly", "worktree", "external"]
TaskState = Literal["queued", "working", "waiting", "done", "failed", "cancelled"]
JobState = Literal["blocked", "pending", "leased", "done", "failed", "dead"]
GateKind = Literal["approval", "clarify", "review"]


class TaskStateEnum(StrEnum):
    QUEUED = "queued"
    WORKING = "working"
    WAITING = "waiting"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobStateEnum(StrEnum):
    BLOCKED = "blocked"
    PENDING = "pending"
    LEASED = "leased"
    DONE = "done"
    FAILED = "failed"
    DEAD = "dead"


class GateKindEnum(StrEnum):
    APPROVAL = "approval"
    CLARIFY = "clarify"
    REVIEW = "review"


class AccessEnum(StrEnum):
    READONLY = "readonly"
    WORKTREE = "worktree"
    EXTERNAL = "external"


class WorkerEventKind(StrEnum):
    PROGRESS = "progress"
    HEARTBEAT = "heartbeat"
    BLOCKED = "blocked"
    COMPLETED = "completed"
    TRANSIENT_ERROR = "transient_error"
    TERMINAL_FAILURE = "terminal_failure"


TERMINAL_TASK_STATES = frozenset({"done", "failed", "cancelled"})


def utcnow() -> datetime:
    return datetime.now(UTC)


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def fold_clip(text: str | None, limit: int = 80) -> str | None:
    if text is None:
        return None
    cleaned = " ".join(str(text).split()).strip()
    return cleaned[:limit] if cleaned else None


class LedgerError(Exception):
    def __init__(self, code: str, message: str, *, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def validate_priority(value: int) -> int:
    if type(value) is not int or not 0 <= value <= 3:
        raise LedgerError("invalid_priority", "优先级必须是 0 至 3 的整数。", status=422)
    return value


@dataclass(frozen=True)
class TaskSpec:
    title: str
    goal: str
    plugin: str
    repo: str | None = None
    priority: int = 2
    continue_task: str | None = None
    after_task: str | None = None
    task_ref: str | None = None
    model: str | None = None
    effort: Literal["low", "medium", "high", "max"] | None = None
    session_id: str = "user:primary"
    access: Access = "readonly"
    requires: tuple[str, ...] = ()
    plugin_sha256: str = ""
    plugin_bundle_uri: str = ""
    executor: str = "claude-code"
    timeout_s: int = 1800
    created_by_turn: str | None = None
    coordinated: bool = False
    request: str = ""
    after_tasks: tuple[str, ...] = ()
    references: tuple[tuple[str, str], ...] = ()
    attachments: tuple[dict[str, Any], ...] = ()
    repo_pin: dict[str, str] | None = None
    text_review: bool = False
    template: str | None = None
    explicit_executor: bool = False
    explicit_model: bool = False
    explicit_template: bool = False


class ArtifactItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str
    uri: str
    sha256: str
    title: str = ""
    size: int = 0


class WorkerEventDetail(BaseModel):
    workspace_path: str | None = Field(default=None,max_length=512)
    model_config = ConfigDict(extra="forbid")
    headline: str = ""
    points: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    changed_files: int = 0
    # Optional DiffStat for timeline UI (event_diff_fields). Absent/None when unknown — never invent counts.
    path: str | None = None
    additions: int | None = None
    deletions: int | None = None
    # Real thinking text from the executor's `type=thinking` frame, plus the provider's
    # own span when it reported one. Absent when the model gave no thinking; never derived
    # from a progress headline or from the answer text.
    kind: str | None = None
    text: str | None = None
    duration_ms: int | None = None


class WorkerEventV2(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_: str = Field(default="pivot.worker-event/v2", alias="schema")
    event_id: str
    job_id: str
    fencing_token: int
    kind: WorkerEventKind
    occurred_at: datetime
    summary: str = Field(default="", max_length=200)
    detail: WorkerEventDetail = Field(default_factory=WorkerEventDetail)
    question: str | None = None
    artifacts: list[ArtifactItem] = Field(default_factory=list)
    lease_token: str | None = None
    session_id: str | None = None


class MessageView(BaseModel):
    task_id: str | None = None
    consumed_by_turn_id: str | None = None
    id: str
    session_id: str
    channel: str
    client_message_id: str
    role: str
    text: str
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    status: str
    turn_id: str | None = None
    created_at: datetime


class ActiveJobView(BaseModel):
    """Read-only projection of the job currently representing a task's run.

    Jobs have no started_at/completed_at columns: both are derived from existing
    job timestamps and events.occurred_at, and stay null when there is no evidence.
    """
    job_id: str
    job_state: JobState
    worker_id: str | None = None
    worker_name: str | None = None
    executor: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    attempts: int = 0
    fencing_token: int = 0


class TaskView(BaseModel):
    active_job: ActiveJobView | None = None
    model_policy: dict[str, Any] = Field(default_factory=dict)
    phase: str = 'legacy'
    progress_summary: str | None = None
    created_by_turn: str | None = None
    id: str
    session_id: str
    state: TaskState
    plugin: str
    access: Access
    repo: str | None = None
    priority: int
    goal: str
    latest_result: str | None = None
    blocker: str | None = None
    next_action: str | None = None
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    iteration: int
    parent_task_id: str | None = None
    after_task_id: str | None = None
    created_at: datetime
    updated_at: datetime


class GateView(BaseModel):
    job_id: str | None = None
    id: str
    session_id: str
    task_id: str | None = None
    kind: GateKind
    payload: dict[str, Any] = Field(default_factory=dict)
    state: str
    expires_at: datetime | None = None
    resolved_by: str | None = None
    created_at: datetime


class GateResolution(BaseModel):
    gate: GateView
    task: TaskView | None = None
    status: str = "resolved"
    # A resolved session clarify (task_id NULL) becomes the next conversational turn;
    # `turn` is that turn's id, None for every other gate.
    turn: str | None = None


class WorkerCredential(BaseModel):
    worker_id: str
    secret: str
    name: str
    labels: dict[str, Any] = Field(default_factory=dict)
    capacity: int


class ClaimResult(BaseModel):
    job_id: str | None = None
    task_id: str | None = None
    lease_token: str | None = None
    envelope: dict[str, Any] | None = None


class EventAck(BaseModel):
    reason: str | None = None
    event_id: str
    status: str
    cancel: bool = False
    commands: list[dict[str, Any]] = Field(default_factory=list)


class ArtifactRef(BaseModel):
    sha256: str
    kind: str
    title: str
    size: int
    uri: str


@dataclass(frozen=True)
class ExpireReport:
    expired_leases: int = 0
    expired_gates: int = 0
    timed_out_jobs: int = 0
    details: list[str] = field(default_factory=list)
    changed_cards: list[tuple[str, str]] = field(default_factory=list)


class Projection(BaseModel):
    session_id: str
    text: str
    active_count: int
    done_count: int
    message_count: int
    truncated: bool = False
    evicted: int = 0
