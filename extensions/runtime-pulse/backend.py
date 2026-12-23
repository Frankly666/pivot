"""Official zero-kernel-edit reference extension: Runtime Pulse (durable via ctx.storage + ctx.config)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pivot_app.ext_sdk import ExtensionBase, ExtensionContext


class RuntimePulsePlugin(ExtensionBase):
    name = "runtime-pulse"
    requires = ("user_router", "ledger")
    provides = ("ext:runtime-pulse",)

    def configure(self, ctx: ExtensionContext) -> None:
        ctx.provide("ext:runtime-pulse", self)
        store = ctx.storage
        cfg = ctx.config

        def _on_turn_committed(_event: dict[str, Any]) -> None:
            if not cfg.get("track_turns", True):
                return
            current = int(store.get("turns_committed", 0) or 0) + 1
            now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            store.set("turns_committed", current)
            store.set("last_turn_at", now)

        ctx.on_turn_post_commit(_on_turn_committed)

        @ctx.get("/ext/runtime-pulse/metrics")
        def metrics() -> dict[str, Any]:
            info = ctx.host.introspect()
            return {
                "plugin": self.name,
                "label": str(cfg.get("label", "脉搏正常")),
                "track_turns": bool(cfg.get("track_turns", True)),
                "turns_committed": int(store.get("turns_committed", 0) or 0),
                "last_turn_at": store.get("last_turn_at"),
                "mounted_plugins": len(info["plugins"]),
                "services_count": len(info["services"]),
                "waterfalls_count": len(info["waterfalls"]),
            }
