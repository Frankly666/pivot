"""Built-in FeaturePlugins mounted into PluginHost.

Each feature owns its router registration and supervised background loop through
`EffectScope`, proving that optional capabilities (Feedback, Schedules, etc.)
plug cleanly into the microkernel without hardcoding startup/teardown in `main.py`.
"""

from __future__ import annotations

import asyncio

from pivot_app.host import EffectScope, PluginHost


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
    """Self-contained Schedules automation extension (background ticker)."""

    name = "schedules"
    requires = ("ledger", "settings")

    def setup(self, host: PluginHost, scope: EffectScope) -> None:
        from pivot_app.api.schedules import run_schedules

        ledger = host.service("ledger")
        cfg = host.service("settings")
        host.on_runtime(lambda rt: rt.spawn("schedules", lambda: run_schedules(ledger, cfg)), plugin=self.name, scope=scope)


def builtin_feature_plugins() -> tuple[CoreLoopsPlugin, FeedbackFeaturePlugin, SchedulesFeaturePlugin]:
    return (CoreLoopsPlugin(), FeedbackFeaturePlugin(), SchedulesFeaturePlugin())
