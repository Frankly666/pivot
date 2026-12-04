"""Worker host loop: claim -> workspace -> materialize skills -> execute -> events -> artifacts."""

from __future__ import annotations

import os
import subprocess
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from pivot_worker.config import WorkerConfig
from pivot_worker.attachments import materialize_attachments
from pivot_worker.executors import ExecutorAdapter, discover_executors
from pivot_worker.guardrails import apply_git_boundary_config, ensure_boundary_guard_shims, strip_control_plane_secrets
from pivot_worker.protocol import WorkerHttpClient
from pivot_worker.watchdog import WatchdogMonitor
from pivot_worker.workspace import materialize_claude_config, prepare_workspace


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_event(job: dict[str, Any], kind: str, summary: str, detail: dict[str, Any], *, question: str | None = None, artifacts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "schema": "pivot.worker-event/v2",
        "event_id": f"evt_{uuid.uuid4().hex[:14]}",
        "job_id": job["job_id"],
        "fencing_token": job["fencing_token"],
        "kind": kind,
        "occurred_at": _iso_now(),
        "summary": summary[:200],
        "detail": detail,
        "question": question,
        "artifacts": artifacts or [],
    }


class WorkerHost:
    """Host orchestrating claim/execute/report over WorkerHttpClient."""

    def __init__(
        self,
        cfg: WorkerConfig,
        *,
        client: WorkerHttpClient | None = None,
        executors: dict[str, ExecutorAdapter] | None = None,
        on_inject: Callable[[str], None] | None = None,
    ) -> None:
        self.cfg = cfg
        self.client = client or WorkerHttpClient(cfg.server_url, cfg.worker_id, cfg.secret)
        self.executors = executors or discover_executors()
        self.on_inject = on_inject

    def executor_inventory(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for name, ex in sorted(self.executors.items()):
            meta = ex.probe()
            caps = [k for k, v in vars(meta.capabilities).items() if v]
            out.append({"name": meta.name, "version": meta.version, "capabilities": caps, "attachment_input": meta.capabilities.attachments})
        return out

    def run_once(self, *, wait_s: int = 0) -> bool:
        job = self.client.claim(free_slots=1, labels=self.cfg.labels, executors=self.executor_inventory(), wait_s=wait_s)
        if not job:
            return False
        self.execute_job(job)
        return True

    def _prepare_job(self, job: dict[str, Any]) -> tuple[dict[str, Any], ExecutorAdapter]:
        ex_name = str(job.get("executor") or "fake")
        adapter = self.executors.get(ex_name)
        if adapter is None or job.get("attachments") and not adapter.probe().capabilities.attachments:
            raise RuntimeError(f"executor does not support attachment handoff: {ex_name}")
        attachment_dir = materialize_attachments(self.client, job, self.cfg.state_dir)
        return ({**job, "attachment_dir": str(attachment_dir)} if attachment_dir else job), adapter

    def execute_job(self, job: dict[str, Any], *, extra_artifacts: list[tuple[str, str, bytes]] | None = None) -> dict[str, Any]:
        lease = str(job.get("lease_token") or "")
        job, adapter = self._prepare_job(job)

        plugin_info = job.get("plugin") or {}
        p_cache = self.cfg.state_dir / "plugins"
        plugin_dir = self.client.ensure_plugin_cached(
            str(plugin_info.get("name") or ""),
            str(plugin_info.get("sha256") or ""),
            str(plugin_info.get("bundle_uri") or ""),
            p_cache,
        )
        ws = prepare_workspace(job, self.cfg.state_dir)
        cfg_dir = materialize_claude_config(self.cfg.state_dir / "configs" / job["job_id"], template_dir=self.cfg.template_dir, plugin_dir=plugin_dir)

        env = dict(os.environ)
        strip_control_plane_secrets(env)
        guard_bin = ensure_boundary_guard_shims(self.cfg.state_dir / "guard_bin")
        env["PATH"] = f"{guard_bin}:{env.get('PATH', '')}"
        env["CLAUDE_CONFIG_DIR"] = str(cfg_dir)
        apply_git_boundary_config(env, external_approved=job.get("access") == "external")

        cmd = adapter.build_cmd(job, ws, config_dir=cfg_dir, plugin_dir=plugin_dir)
        proc = subprocess.Popen(cmd, cwd=str(ws), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        watchdog = WatchdogMonitor()
        last_ack: dict[str, Any] = {}
        try:
            assert proc.stdout is not None
            final_emitted = False
            for parsed in adapter.parse(iter(proc.stdout.readline, "")):
                warn = watchdog.record_output(parsed.summary)
                if warn:
                    self.client.send_event(_make_event(job, "progress", warn, {"headline": warn, "points": [], "risks": [warn]}), lease_token=lease)
                uploaded_refs: list[dict[str, Any]] = []
                if parsed.kind == "completed":
                    final_emitted = True
                    for kind, title, data in extra_artifacts or []:
                        ref = self.client.upload_artifact(data, job_id=job["job_id"], lease_token=lease, kind=kind, title=title)
                        uploaded_refs.append(ref)
                ev = _make_event(job, parsed.kind, parsed.summary, parsed.detail, question=parsed.question, artifacts=uploaded_refs)
                last_ack = self.client.send_event(ev, lease_token=lease)
                for c in last_ack.get("commands") or []:
                    if c.get("kind") == "inject" and self.on_inject:
                        self.on_inject(str((c.get("payload") or {}).get("text") or ""))
                if last_ack.get("cancel"):
                    adapter.cancel(proc)
                    return last_ack
                if parsed.kind in {"completed", "blocked", "transient_error", "terminal_failure"}:
                    final_emitted = True
                    break
            rc = proc.wait(timeout=10)
            if not final_emitted:
                kind = "completed" if rc == 0 else "transient_error"
                last_ack = self.client.send_event(_make_event(job, kind, f"exit={rc}", {"headline": f"进程结束 exit={rc}", "points": [], "risks": []}), lease_token=lease)
        finally:
            if proc.poll() is None:
                adapter.cancel(proc)
        return last_ack
