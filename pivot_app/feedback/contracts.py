"""Only explicit user input may cross this boundary."""
from __future__ import annotations

import base64
from datetime import datetime
from pivot_app.attachments import detect_content
from pivot_ledger import LedgerError
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from pivot_ledger.redact import has_credential

LIMIT = 12 * 1024 * 1024
Status = Literal["pending", "processing", "verifying", "resolved"]
ReasonCode = Literal[
    "analysis_fallback", "github_auth", "github_repo", "github_rate_limit",
    "github_timeout", "github_unknown", "reconcile_pending",
]
PublishStage = Literal["analysis", "local", "reconcile", "published"]


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command: UUID
    description: str = Field(default="", max_length=4000)
    images: list[str] = Field(default_factory=list, max_length=6)

    def unpack(self) -> tuple[list[bytes], list[str]]:
        if not self.description.strip() and not self.images:
            raise ValueError("empty")
        if "\x00" in self.description or has_credential(self.description):
            raise ValueError("sensitive")
        images, types = [], []
        total = 0
        for encoded in self.images:
            raw = base64.b64decode(encoded, validate=True)
            total += len(raw)
            if not raw or total > LIMIT:
                raise ValueError("size")
            types.append(inspect_image(raw))
            images.append(raw)
        return images, types


def inspect_image(data: bytes) -> str:
    try:
        mime, _ = detect_content(data)
    except LedgerError:
        raise ValueError("invalid image") from None
    if mime not in {"image/png", "image/jpeg"}:
        raise ValueError("invalid image")
    return mime


class Analysis(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_min_length=1, str_max_length=800)
    title: str = Field(max_length=80)
    category: Literal["功能异常", "体验建议", "性能问题", "其他"]
    summary: str
    actual: str
    expected: str
    investigation: str


class Receipt(BaseModel):
    id: UUID


class HistoryItem(Receipt):
    created_at: datetime
    description: str
    count: int
    status: Status
    title: str | None
    retrying: bool
    issue: int | None
    reason_code: ReasonCode | None = None
    publish_stage: PublishStage = "analysis"
    post_uncertain: bool = False
