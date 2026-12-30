from __future__ import annotations
import asyncio
from typing import Any
from pivot_app.host import EffectScope, PluginHost
from pivot_ledger.policy import DefaultReceiptPolicy, ReceiptPolicy
class HostReceiptPolicy:
    def __init__(self, host: PluginHost, base: ReceiptPolicy | None = None) -> None:
        self._host, self._base = host, base or DefaultReceiptPolicy()
    def hold_review_revision(self, task: Any) -> int | None:
        return self._host.run_waterfall("receipt/hold-review", {"task": task},
            lambda p: self._base.hold_review_revision(p["task"]))
    def check_receipt(self, db: Any, job: Any, task: Any | None, summary: str,
        detail: dict[str, Any], artifacts: list[Any], *, hold_review: bool,
        base_error: str | None) -> str | None:
        payload = {"db": db, "job": job, "task": task, "summary": summary, "detail": detail,
            "artifacts": artifacts, "hold_review": hold_review, "base_error": base_error}
        return self._host.run_waterfall("receipt/check", payload, lambda p: self._base.check_receipt(
            p["db"], p["job"], p["task"], p["summary"], p["detail"], p["artifacts"],
            hold_review=p["hold_review"], base_error=p["base_error"]))
    def evaluate_delivery(self, db: Any, task: Any, plan: Any, successes: dict[str, Any],
        missing: list[str], *, hold_review: bool, review_revision: int | None) -> tuple[str, str] | None:
        payload = {"db": db, "task": task, "plan": plan, "successes": successes,
            "missing": missing, "hold_review": hold_review, "review_revision": review_revision}
        return self._host.run_waterfall("receipt/evaluate-delivery", payload,
            lambda p: self._base.evaluate_delivery(p["db"], p["task"], p["plan"],
            p["successes"], p["missing"], hold_review=p["hold_review"],
            review_revision=p["review_revision"]))
def _feature(name, plugin_name, requires, setup, provides=()):
    return type(name, (), {"__module__": __name__, "name": plugin_name, "requires": requires, "provides": provides, "setup": staticmethod(setup)})
def _setup_core(host: PluginHost, scope: EffectScope) -> None:
    from pivot_app.compression import compact
    from pivot_app.coordinator import pump
    from pivot_app.main import _run_expire_loop
    app, cfg = host.service("app"), host.service("settings")
    ledger, runner = host.service("ledger"), host.service("runner")
    terminals, worker = host.service("terminals"), host.service("local_worker")
    def start(rt_scope: EffectScope) -> None:
        rt_scope.effect(ledger.dispose, label="ledger.dispose")
        rt_scope.effect(runner.close, label="runner.close")
        rt_scope.spawn("compression", lambda: compact(runner))
        rt_scope.spawn("coordinator", lambda: pump(runner))
        rt_scope.spawn("expire", lambda: _run_expire_loop(app, cfg, ledger, runner, terminals))
        rt_scope.effect(lambda: asyncio.to_thread(worker.close), label="local_worker.close")
    host.on_runtime(start, plugin="core-loops", scope=scope)
def _setup_executors(host: PluginHost, scope: EffectScope) -> None:
    from pivot_app.api.executors import register_executor_routes
    register_executor_routes(*(host.service(key) for key in ("user_router", "ledger", "settings", "catalog", "local_worker")), bus=host.service("bus"))
def _setup_capabilities(host: PluginHost, scope: EffectScope) -> None:
    from pivot_app.api.capability_routes import register_capability_routes
    from pivot_app.api.conversation_drafts import register_conversation_drafts
    from pivot_app.api.marketplace_routes import register_marketplace_routes
    from pivot_app.api.worker_templates import register_worker_template_routes
    from pivot_app.api.workflow_imports import register_workflow_imports
    router, ledger = host.service("user_router"), host.service("ledger")
    plugins, settings = host.service("plugins"), host.service("settings")
    register_capability_routes(router, ledger, plugins, settings)
    register_worker_template_routes(router, ledger, settings, bus=host.service("bus"))
    register_marketplace_routes(router, ledger, plugins, settings, bus=host.service("bus"))
    register_conversation_drafts(router, ledger, settings, plugins)
    register_workflow_imports(router, ledger, plugins, settings)
def _setup_takeover(host: PluginHost, scope: EffectScope) -> None:
    from pivot_app.api.git_evidence import register_owner_git_evidence
    from pivot_app.api.takeover import register_takeover_routes
    router, ledger, settings = (host.service(k) for k in ("user_router", "ledger", "settings"))
    register_owner_git_evidence(router, ledger, settings)
    register_takeover_routes(router, ledger, settings, host.service("terminals"))
def _setup_feedback(host: PluginHost, scope: EffectScope) -> None:
    from pivot_app.feedback.runtime import Feedback
    feedback = Feedback(*(host.service(k) for k in ("ledger", "settings", "catalog")))
    host.provide("feedback", feedback, scope=scope)
    host.service("app").include_router(feedback.router)
    host.on_runtime(lambda rt: rt.spawn("feedback", feedback.run), plugin="feedback", scope=scope)
def _setup_schedules(host: PluginHost, scope: EffectScope) -> None:
    from pivot_app.api.schedules import register_schedules, run_schedules
    ledger, cfg = host.service("ledger"), host.service("settings")
    register_schedules(host.service("user_router"), ledger, cfg)
    host.on_runtime(lambda rt: rt.spawn("schedules", lambda: run_schedules(ledger, cfg)), plugin="schedules", scope=scope)
CoreLoopsPlugin = _feature("CoreLoopsPlugin", "core-loops",
    ("app", "settings", "ledger", "runner", "terminals", "local_worker"), _setup_core)
ExecutorsFeaturePlugin = _feature("ExecutorsFeaturePlugin", "executors", ("user_router", "ledger", "settings", "catalog", "local_worker"), _setup_executors)
CapabilitiesFeaturePlugin = _feature("CapabilitiesFeaturePlugin", "capabilities", ("user_router", "ledger", "plugins", "settings", "bus"), _setup_capabilities)
TakeoverFeaturePlugin = _feature("TakeoverFeaturePlugin", "takeover", ("user_router", "ledger", "settings", "terminals"), _setup_takeover)
FeedbackFeaturePlugin = _feature("FeedbackFeaturePlugin", "feedback", ("app", "ledger", "settings", "catalog"), _setup_feedback, ("feedback",))
SchedulesFeaturePlugin = _feature("SchedulesFeaturePlugin", "schedules", ("user_router", "ledger", "settings"), _setup_schedules)
def builtin_feature_plugins() -> tuple[object, ...]:
    classes = (CoreLoopsPlugin, ExecutorsFeaturePlugin, CapabilitiesFeaturePlugin,
        TakeoverFeaturePlugin, FeedbackFeaturePlugin, SchedulesFeaturePlugin)
    return tuple(cls() for cls in classes)
