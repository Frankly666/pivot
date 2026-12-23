"""Built-in FeaturePlugins mounted into PluginHost.

Every optional capability domain—Executors, Capabilities, Schedules, Takeover,
Feedback, and CoreLoops—mounts its HTTP routes and supervised background loops
through `PluginHost` + `EffectScope`. Adding new domains requires zero kernel edits.
"""

from __future__ import annotations

import asyncio
from typing import Any

from pivot_app.host import EffectScope, PluginHost
from pivot_ledger.policy import DefaultReceiptPolicy, ReceiptPolicy


class HostReceiptPolicy:
    """Bridges PluginHost waterfall hooks into Ledger's ReceiptPolicy seam."""

    def __init__(self, host: PluginHost, base: ReceiptPolicy | None = None) -> None:
        self._host = host
        self._base = base or DefaultReceiptPolicy()

    def hold_review_revision(self, task: Any) -> int | None:
        return self._host.run_waterfall(
            "receipt/hold-review",
            {"task": task},
            lambda p: self._base.hold_review_revision(p["task"]),
        )

    def check_receipt(
        self, db: Any, job: Any, task: Any | None, summary: str, detail: dict[str, Any],
        artifacts: list[Any], *, hold_review: bool, base_error: str | None,
    ) -> str | None:
        payload = {
            "db": db, "job": job, "task": task, "summary": summary, "detail": detail,
            "artifacts": artifacts, "hold_review": hold_review, "base_error": base_error,
        }
        return self._host.run_waterfall(
            "receipt/check",
            payload,
            lambda p: self._base.check_receipt(
                p["db"], p["job"], p["task"], p["summary"], p["detail"], p["artifacts"],
                hold_review=p["hold_review"], base_error=p["base_error"],
            ),
        )

    def evaluate_delivery(
        self, db: Any, task: Any, plan: Any, successes: dict[str, Any], missing: list[str],
        *, hold_review: bool, review_revision: int | None,
    ) -> tuple[str, str] | None:
        payload = {
            "db": db, "task": task, "plan": plan, "successes": successes,
            "missing": missing, "hold_review": hold_review, "review_revision": review_revision,
        }
        return self._host.run_waterfall(
            "receipt/evaluate-delivery",
            payload,
            lambda p: self._base.evaluate_delivery(
                p["db"], p["task"], p["plan"], p["successes"], p["missing"],
                hold_review=p["hold_review"], review_revision=p["review_revision"],
            ),
        )


class CoreLoopsPlugin:
    """Supervises core control-plane loops: compression, coordinator, and expiry."""

    name = "core-loops"
    requires = ("app", "settings", "ledger", "runner", "terminals", "local_worker")

    def setup(self, host: PluginHost, scope: EffectScope) -> None:
        app = host.service("app")
        cfg = host.service("settings")
        ledger = host.service("ledger")
        runner = host.service("runner")
        terminals = host.service("terminals")
        local_worker = host.service("local_worker")

        def _start(rt_scope: EffectScope) -> None:
            from pivot_app.compression import compact
            from pivot_app.coordinator import pump
            from pivot_app.main import _run_expire_loop

            rt_scope.effect(ledger.dispose, label="ledger.dispose")
            rt_scope.effect(runner.close, label="runner.close")
            rt_scope.spawn("compression", lambda: compact(runner))
            rt_scope.spawn("coordinator", lambda: pump(runner))
            rt_scope.spawn("expire", lambda: _run_expire_loop(app, cfg, ledger, runner, terminals))
            rt_scope.effect(lambda: asyncio.to_thread(local_worker.close), label="local_worker.close")

        host.on_runtime(_start, plugin=self.name, scope=scope)


class ExecutorsFeaturePlugin:
    """Mounts executor profile & onboarding routes onto user_router."""

    name = "executors"
    requires = ("user_router", "ledger", "settings", "catalog", "local_worker")

    def setup(self, host: PluginHost, scope: EffectScope) -> None:
        from pivot_app.api.executors import register_executor_routes

        register_executor_routes(
            host.service("user_router"),
            host.service("ledger"),
            host.service("settings"),
            host.service("catalog"),
            host.service("local_worker"),
        )


class CapabilitiesFeaturePlugin:
    """Mounts capabilities library, conversation drafts, and workflow import routes."""

    name = "capabilities"
    requires = ("user_router", "ledger", "plugins", "settings")

    def setup(self, host: PluginHost, scope: EffectScope) -> None:
        from pivot_app.api.capabilities import register_capability_routes
        from pivot_app.api.conversation_drafts import register_conversation_drafts
        from pivot_app.api.workflow_imports import register_workflow_imports

        router = host.service("user_router")
        ledger = host.service("ledger")
        plugins = host.service("plugins")
        settings = host.service("settings")
        register_capability_routes(router, ledger, plugins, settings)
        register_conversation_drafts(router, ledger, settings, plugins)
        register_workflow_imports(router, ledger, plugins, settings)


class TakeoverFeaturePlugin:
    """Mounts owner git-evidence and terminal takeover routes."""

    name = "takeover"
    requires = ("user_router", "ledger", "settings", "terminals")

    def setup(self, host: PluginHost, scope: EffectScope) -> None:
        from pivot_app.api.git_evidence import register_owner_git_evidence
        from pivot_app.api.takeover import register_takeover_routes

        router = host.service("user_router")
        ledger = host.service("ledger")
        settings = host.service("settings")
        register_owner_git_evidence(router, ledger, settings)
        register_takeover_routes(router, ledger, settings, host.service("terminals"))


class FeedbackFeaturePlugin:
    """Self-contained Feedback inbox extension (router + background publisher)."""

    name = "feedback"
    requires = ("app", "ledger", "settings", "catalog")
    provides = ("feedback",)

    def setup(self, host: PluginHost, scope: EffectScope) -> None:
        from pivot_app.feedback.runtime import Feedback

        feedback = Feedback(host.service("ledger"), host.service("settings"), host.service("catalog"))
        host.provide("feedback", feedback, scope=scope)
        host.service("app").include_router(feedback.router)
        host.on_runtime(lambda rt: rt.spawn("feedback", feedback.run), plugin=self.name, scope=scope)


class SchedulesFeaturePlugin:
    """Self-contained Schedules automation extension (HTTP routes + background ticker)."""

    name = "schedules"
    requires = ("user_router", "ledger", "settings")

    def setup(self, host: PluginHost, scope: EffectScope) -> None:
        from pivot_app.api.schedules import register_schedules, run_schedules

        ledger = host.service("ledger")
        cfg = host.service("settings")
        register_schedules(host.service("user_router"), ledger, cfg)
        host.on_runtime(lambda rt: rt.spawn("schedules", lambda: run_schedules(ledger, cfg)), plugin=self.name, scope=scope)


def builtin_feature_plugins() -> tuple[object, ...]:
    return (
        CoreLoopsPlugin(),
        ExecutorsFeaturePlugin(),
        CapabilitiesFeaturePlugin(),
        TakeoverFeaturePlugin(),
        FeedbackFeaturePlugin(),
        SchedulesFeaturePlugin(),
    )
