"""The private owner's rail order is UI state, never prompt memory."""

import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import text

from pivot_app.api.coding_projects import private_web
from pivot_app.settings import AppSettings
from pivot_ledger import Ledger, schema as S
from pivot_ledger.types import utcnow

Slot = Annotated[str, StringConstraints(pattern=r"^(work|chat|magpie|settings|(screen|action):[a-zA-Z0-9._-]{1,64})$")]


class NavigationOrder(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(ge=0)
    order: list[Slot] = Field(max_length=128)

    @field_validator("order")
    @classmethod
    def distinct(cls, order: list[str]) -> list[str]:
        if len(set(order)) != len(order):
            raise ValueError("不能重复放置导航入口")
        return order


def register_navigation(router: APIRouter, ledger: Ledger, settings: AppSettings) -> None:
    def owner(request: Request, response: Response) -> str:
        private_web(request, settings)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Vary"] = "Cookie"
        return hmac.digest(settings.terminal_cookie.encode(), b"pivot/navigation/v1", "sha256").hex()

    @router.get("/navigation")
    def get_navigation(key: str = Depends(owner)) -> NavigationOrder:
        with ledger.readonly() as db:
            row = db.get(S.Setting, ("navigation", key))
            return NavigationOrder(**row.value) if row else NavigationOrder(revision=0, order=[])

    @router.put("/navigation")
    def set_navigation(body: NavigationOrder, key: str = Depends(owner)) -> NavigationOrder:
        with ledger._tx() as db:
            # Serialize first writes too, when there is no row to lock yet.
            db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key})
            row = db.get(S.Setting, ("navigation", key))
            if body.revision != (row.value["revision"] if row else 0):
                raise HTTPException(409, "另一台设备已调整导航，请按最新顺序重试。")
            saved = NavigationOrder(revision=body.revision + 1, order=body.order)
            if not row:
                row = S.Setting(namespace="navigation", key=key)
                db.add(row)
            row.value, row.updated_at = saved.model_dump(), utcnow()
        return saved
