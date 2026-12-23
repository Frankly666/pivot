"""Official zero-kernel-edit reference extension: Runtime Pulse."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pivot_app.ext_sdk import ExtensionBase, ExtensionContext


class RuntimePulsePlugin(ExtensionBase):
    name = "runtime-pulse"
    requires = ("user_router",)
    provides = ("ext:runtime-pulse",)

    def __init__(self) -> None:
        self.turns_committed = 0
        self.last_turn_at: str | None = None

    def configure(self, ctx: ExtensionContext) -> None:
        ctx.provide("ext:runtime-pulse", self)

        def _on_turn_committed(_event: dict[str, Any]) -> None:
            self.turns_committed += 1
            self.last_turn_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        ctx.on_turn_post_commit(_on_turn_committed)

        @ctx.get("/ext/runtime-pulse/metrics")
        def metrics() -> dict[str, Any]:
            info = ctx.host.introspect()
            return {
                "plugin": self.name,
                "turns_committed": self.turns_committed,
                "last_turn_at": self.last_turn_at,
                "mounted_plugins": len(info["plugins"]),
                "services_count": len(info["services"]),
                "waterfalls_count": len(info["waterfalls"]),
            }
