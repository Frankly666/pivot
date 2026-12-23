"""Worker host loop: claim -> workspace -> materialize skills -> execute -> events -> artifacts."""

from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import threading
import uuid
from datetime import datetime, timezone
from contextlib import suppress
from functools import partial
from pathlib import Path
from typing import Any, Callable

from pivot_worker.config import WorkerConfig, runtime_labels
from pivot_worker.pinned_repo import WorkspaceBindingError, evidence_detail, repo_inventory, without_local_roots
from pivot_worker import input_only
from pivot_worker.attachments import materialize_attachments
from pivot_worker.executors import (
    DEFAULT_READONLY_FALLBACK_MODEL,
    DEFAULT_READONLY_MODEL,
    FINAL_KINDS,
    ClaudeCodeExecutor,
    ExecutorAdapter,
    ParsedOutput,
    discover_executors,
    fold_line,
)
from pivot_worker.guardrails import apply_git_boundary_config, ensure_boundary_guard_shims, strip_control_plane_secrets
from pivot_worker.procguard import ChildGroupRegistry, ChildRecordStore, JobChild, kill_group_if_ours, reap_orphans, spawn_contained, start_guardian, stop_guardian
from pivot_worker.protocol import WorkerHttpClient
from pivot_worker.receipt import replay_pending, send_terminal, submit_completion
from pivot_worker.terminal import TerminalManager
from pivot_worker.watchdog import WatchdogMonitor
from pivot_worker.workspace import materialize_claude_config, prepare_workspace, worktree_for


def _startup_failure(exc: Exception) -> tuple[str, str, str]:
    """Map startup failures to stable, safe user-facing receipt fields."""
    from pivot_worker.references import SourceHandoffError

    if isinstance(exc, SourceHandoffError):
        labels = {
            "source_report_invalid": ("来源报告无效", "已校验的来源报告格式或摘要不合法。"),
            "source_report_unavailable": ("来源报告不可用", "已校验的来源报告当前无法读取。"),
            "source_report_empty": ("来源报告为空", "来源报告没有可核对的正文。"),
            "source_report_too_large": ("来源报告过大", "来源报告超过当前执行器可安全交接的范围。"),
        }
        if exc.code in labels:
            headline, summary = labels[exc.code]
            return headline, summary, exc.code
        return "执行器无法启动", "执行器未能启动，未执行任何动作。", "executor_unavailable"
    text = str(exc)
    if "no matching executor capability" in text:
        return "缺少匹配执行器", "本机没有可用的匹配执行器。", "executor_missing"
    if "managed Worker needs the dispatched gateway model id" in text:
        return "模型参数无效", "托管执行器缺少有效的网关模型标识。", "model_invalid"
    if "Magpie authorization" in text:
        return "网关认证缺失", "托管执行器缺少网关认证。", "gateway_auth_missing"
    if "input-only" in text or "input_only" in text:
        return "输入隔离不可用", "该任务不符合只读输入隔离要求。", "input_isolation_unavailable"
    if "reference paths" in text or "job envelope" in text:
        return "任务信封无效", "任务信封包含不允许的内部路径字段。", "invalid_job_envelope"
    if "attachment" in text:
        return "附件交接不支持", "所选执行器不支持该附件交接。", "attachment_unsupported"
    return "执行器无法启动", "执行器未能启动，未执行任何动作。", "executor_unavailable"

_END = object()
_POLL_S = 0.2
_MAX_SEND_FAILURES = 3
_GOAL_BOILERPLATE = re.compile(
    r"^\s*(?:【[^】]{0,40}只读[^】]{0,40}】|只读任务[^。\n]*[。]?\s*|严禁修改[^。\n]*[。]?\s*|禁止修改[^。\n]*[。]?\s*|项目根\s*[:：]\s*[^\s。；]+[。；\s]*)+"
)


def _report_title(report: str, goal: str) -> str:
    for line in report.splitlines()[:20]:
        raw = line.strip()
        if not raw.startswith("#"):
            continue
        heading = re.sub(r"^#+\s*", "", raw)
        heading = re.sub(r"^(?:只读)?(?:排查|核查|分析|检查)?报告\s*[:：]\s*", "", heading).strip()
        heading = re.sub(r"[\\/:*?\"<>|]+", "-", heading).strip(" -.")
        if len(heading) >= 4:
            return f"{heading[:36]}.md"
    cleaned = _GOAL_BOILERPLATE.sub("", goal).strip()
    cleaned = re.sub(r"[\\/:*?\"<>|]+", "-", fold_line(cleaned, 36)).strip(" -.")
    return f"{cleaned or 'report'}.md"


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_event(job: dict[str, Any], kind: str, summary: str, detail: dict[str, Any], *, question: str | None = None, artifacts: list[dict[str, Any]] | None = None, session_id: str | None = None) -> dict[str, Any]:
    return {
        "schema": "pivot.worker-event/v2",
        "event_id": f"evt_{uuid.uuid4().hex[:14]}",
        "job_id": job["job_id"],
        "fencing_token": job["fencing_token"],
        "kind": kind,
        "occurred_at": _iso_now(),
        "summary": summary[:200],
        "detail": {k: v for k, v in detail.items() if k != "session_id"},
        "session_id": session_id,
        "question": question,
        "artifacts": artifacts or [],
    }


def _is_refused(ack: dict[str, Any]) -> bool:
    """The control plane no longer accepts this execution: an explicit cancel or any terminal rejection."""
    return bool(ack.get("cancel")) or str(ack.get("status") or "").startswith("rejected_")


def _pump_output(adapter: ExecutorAdapter, proc: subprocess.Popen[str], outbox: queue.Queue[Any], on_session: Callable[[str], None] | None = None) -> None:
    """Read the executor stream off the main loop so heartbeats never depend on stdout."""
    try:
        assert proc.stdout is not None
        for parsed in adapter.parse(iter(proc.stdout.readline, "")):
            if on_session is not None and parsed.session_id:
                on_session(parsed.session_id)
            outbox.put(parsed)
    except Exception as exc:  # noqa: BLE001 - a broken parser is a missing receipt, never a success
        outbox.put(("parse_error", repr(exc)[:120]))
    finally:
        outbox.put(_END)


def _reap(proc: subprocess.Popen[str], adapter: ExecutorAdapter) -> int:
    try:
        return int(proc.wait(timeout=10))
    except subprocess.TimeoutExpired:
        adapter.cancel(proc)
        return int(proc.wait(timeout=10))


class _Heartbeat(threading.Thread):
    """Lease renewal and watchdog signals that never wait for the executor's stdout.

    It only reports; closing a job stays with the ledger. A refusal or a lost control plane stops the child.
    """

    def __init__(self, send: Callable[..., dict[str, Any]], adapter: ExecutorAdapter, proc: subprocess.Popen[str], watchdog: WatchdogMonitor, interval_s: float, lock: threading.Lock) -> None:
        super().__init__(daemon=True, name="pivot-worker-heartbeat")
        self._send, self._adapter, self._proc, self._watchdog = send, adapter, proc, watchdog
        self._interval_s, self._lock = interval_s, lock
        self._stopping = threading.Event()  # not `_stop`: that name belongs to threading.Thread
        self._failures = 0
        self._epoch, self._warned = watchdog.last_output_at, False
        self.halt = threading.Event()
        self.refusal: dict[str, Any] = {}

    def stop(self) -> None:
        self._stopping.set()
        self.join(timeout=5.0)

    def run(self) -> None:
        while not self._stopping.wait(self._interval_s) and self._tick():
            pass

    def _signals(self) -> list[dict[str, Any]]:
        acks = [self._send("heartbeat", "心跳", {"headline": "心跳", "points": [], "risks": []})]
        if _is_refused(acks[0]) or self._proc.poll() is not None:
            # Do not send a progress signal after refusal or while uploading after exit.
            return acks
        if self._watchdog.last_output_at != self._epoch:  # new output restarts the silence window
            self._epoch, self._warned = self._watchdog.last_output_at, False
        warn = self._watchdog.check_silence()
        if warn and (not self._warned or warn.endswith("hard_limit")):  # one signal per silent stretch, not one per heartbeat
            self._warned = True
            acks.append(self._send("progress", warn, {"headline": warn, "points": list(self._watchdog.recent_summaries), "risks": [warn]}))
        return acks

    def _tick(self) -> bool:
        try:
            refused = next((a for a in self._signals() if _is_refused(a)), None)
        except Exception:  # noqa: BLE001 - an unreachable control plane cannot renew the lease
            self._failures += 1
            if self._failures < _MAX_SEND_FAILURES:
                return True
            self.refusal = {"status": "control_plane_unreachable", "cancel": False, "commands": []}
        else:
            self._failures = 0
            if refused is None:
                return True
            self.refusal = refused
        # Cancellation releases the stream reader. Publish the refusal first so
        # EOF cannot race ahead and be reported as a separate terminal failure.
        self.halt.set()
        with self._lock:
            if self._proc.poll() is None:
                self._adapter.cancel(self._proc)
        return False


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
        self.executors = executors or self._discover(cfg)
        self.on_inject = on_inject
        self.heartbeat_interval_s = cfg.heartbeat_interval_s
        self.silence_timeout_s = cfg.silence_timeout_s
        self._cancel_lock = threading.Lock()
        self.child_records = ChildRecordStore(cfg.state_dir)  # what a crash leaves for the next start to reap
        # A signal handler kills the groups and deletes their records in one go, before the process leaves.
        self.children = ChildGroupRegistry(on_release=lambda child: self.child_records.remove(child.job_id))  # executor process groups this Worker is responsible for
        from pivot_worker.terminal_io import TerminalIO
        self.io = TerminalIO(self)
        self.terminals = TerminalManager(cfg.state_dir, self.children, self.child_records)

    @staticmethod
    def _discover(cfg: WorkerConfig) -> dict[str, ExecutorAdapter]:
        """Only the executors this Worker is configured to offer; the fake executor is never advertised."""
        from pivot_worker.cli_adapters import CodexExecutor, CursorExecutor, PiExecutor
        found = discover_executors([cfg.state_dir / "executors"])
        model_kw = {"model_map": cfg.model_map, "readonly_model": cfg.readonly_model or DEFAULT_READONLY_MODEL, "fallback_model": cfg.fallback_model or DEFAULT_READONLY_FALLBACK_MODEL}
        if isinstance(found.get("claude-code"), ClaudeCodeExecutor):
            if cfg.managed_gateway_url:
                model_kw["fallback_model"] = ""
            found["claude-code"] = ClaudeCodeExecutor(binary=cfg.managed_claude_bin or cfg.managed_bins.get("claude-code", ""), **model_kw)
        if cfg.managed_bins.get("codex") or isinstance(found.get("codex"), CodexExecutor):
            found["codex"] = CodexExecutor(readonly_model=model_kw["readonly_model"], binary=cfg.managed_bins.get("codex", ""))
        if cfg.managed_bins.get("pi") or isinstance(found.get("pi"), PiExecutor):
            found["pi"] = PiExecutor(readonly_model=model_kw["readonly_model"], binary=cfg.managed_bins.get("pi", ""))
        if cfg.managed_bins.get("cursor") or isinstance(found.get("cursor"), CursorExecutor):
            found["cursor"] = CursorExecutor(binary=cfg.managed_bins.get("cursor", ""))
        return {name: found[name] for name in cfg.enabled_executors if name in found and name != "fake"}

    def executor_inventory(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for name, ex in sorted(self.executors.items()):
            meta = ex.probe()
            caps = [k for k, v in vars(meta.capabilities).items() if v]
            out.append({"name": meta.name, "version": meta.version, "capabilities": caps, "attachment_input": meta.capabilities.attachments})
        return out

    def run_once(self, *, wait_s: int = 0) -> bool:
        self.io.start()
        replay_pending(self.cfg, self.client)
        job = self._claim(wait_s)
        if not job:
            return False
        for cmd in job.get("commands") or []:
            self.handle_command(cmd)
        self.execute_job(job)
        return True

    def _claim(self, wait_s: int) -> dict[str, Any] | None:
        labels = runtime_labels(self.cfg.labels)
        if labels["os"] == "unsupported":
            return None
        linux = labels["os"] == "linux" and not self.cfg.managed_gateway_url
        inventory = self.executor_inventory()
        darwin_resume = labels["os"] == "darwin" and any(x["name"] == "claude-code" and x["version"] != "unavailable" for x in inventory)
        caps = {"terminal": linux or darwin_resume, "readonly_only": self.cfg.readonly_only,
                "input_only_v1": linux and type(self.executors.get("claude-code")) is ClaudeCodeExecutor}
        supports_coding = (linux and not self.cfg.readonly_only and labels.get("git")
                           and any(x["name"] == "claude-code" and x["version"] != "unavailable" for x in inventory))
        repos = repo_inventory(self.cfg.project_root, self.cfg.projects) if supports_coding else {}
        if repos:
            caps["pinned_repo_v1"] = True
        try:
            return self.client.claim(free_slots=1, labels=labels, executors=inventory, wait_s=wait_s, capabilities=caps,
                                     **({"pinned_repos": repos} if repos else {}))
        except TypeError:  # legacy test doubles
            return self.client.claim(free_slots=1, labels=labels, executors=self.executor_inventory(), wait_s=wait_s)

    def handle_command(self, command: dict[str, Any]) -> None:
        if (not self.cfg.managed_gateway_url or command.get("kind") == "close_terminal"
                or (command.get("kind") == "open_terminal" and (command.get("payload") or {}).get("mode") == "resume")):
            self.terminals.handle(command)

    def _prepare_job(self, job: dict[str, Any]) -> tuple[dict[str, Any], ExecutorAdapter, tuple[Path, ...]]:
        ex_name = str(job.get("executor") or "")
        if self.cfg.managed_gateway_url and ex_name != "cursor":
            model = job.get("model")
            if not isinstance(model, str) or "/" not in model or model.startswith("-") or any(c.isspace() for c in model):
                raise RuntimeError("managed Worker needs the dispatched gateway model id")
        adapter = self.executors.get(ex_name)
        if adapter is None:
            raise RuntimeError(f"no matching executor capability for job: {ex_name!r}")
        if any(key in job for key in ("attachment_files", "attachment_dir", "reference_files", "reference_dir")):
            raise RuntimeError("attachment or reference paths must come from this Worker")
        if "input_only_v1" in job:
            if self.cfg.managed_gateway_url:
                raise RuntimeError("managed Worker does not offer input-only isolation")
            input_only.validate(job, adapter)
        if job.get("attachments") and not adapter.probe().capabilities.attachments:
            raise RuntimeError(f"executor does not support attachment handoff: {ex_name}")
        from pivot_worker.references import with_sources
        job = with_sources(self.client, job, self.cfg.state_dir)
        files = materialize_attachments(self.client, job, self.cfg.state_dir)
        if files:
            job = {**job, "attachment_dir": str(files[0].parent)}
            if (job.get("access") or "readonly") == "readonly" and isinstance(adapter, ClaudeCodeExecutor):
                job["attachment_files"] = tuple(map(str, files))
        reference_files = tuple(Path(path) for path in job.get("reference_files") or ())
        return job, adapter, files + reference_files

    def reap_orphans(self) -> list[dict[str, Any]]:
        """Kill executor groups a previous Worker left behind, if they still are that Job's executor."""
        return reap_orphans(self.child_records, log=lambda line: print(line, flush=True))

    def kill_children(self) -> None:
        """The Worker's last act: no executor or bypass PTY group outlives it."""
        self.io.stop.set()
        self.terminals.close_all()
        self.children.kill_all()

    def _launch(self, job, adapter):
        from pivot_worker.cli_adapters import CodexExecutor, CursorExecutor, PiExecutor, materialize_codex_config, materialize_pi_config
        if "input_only_v1" in job:
            return input_only.launch(job, adapter, self.cfg.state_dir, spawn_contained)
        ws = prepare_workspace(job, self.cfg.state_dir, project_root=self.cfg.project_root, projects=self.cfg.projects)
        plugin_info = job.get("plugin") or {}
        plugin_dir = self.client.ensure_plugin_cached(str(plugin_info.get("name") or ""),
            str(plugin_info.get("sha256") or ""), str(plugin_info.get("bundle_uri") or ""), self.cfg.state_dir / "plugins")
        equipment = list(job.get("equipment") or [])
        cfg_dir = self.cfg.state_dir / "configs" / str(job["job_id"])
        fetch = getattr(self.client, "fetch_skill", None)
        gateway = None
        if self.cfg.managed_gateway_url:
            token = os.environ.get("PIVOT_MAGPIE_TOKEN")
            if not token and not isinstance(adapter, CursorExecutor):
                raise RuntimeError("managed Worker needs its configured Magpie authorization")
            if token:
                gateway = (self.cfg.managed_gateway_url, token)
        env = dict(os.environ)
        strip_control_plane_secrets(env)
        if isinstance(adapter, CodexExecutor):
            materialized = materialize_codex_config(cfg_dir, job_model=job.get("model"), gateway=gateway)
            if gateway is not None:
                env = {"HOME": str(self.cfg.state_dir / "home"), "PATH": os.defpath, "LANG": "C.UTF-8", "CODEX_API_KEY": gateway[1]}
            env["CODEX_HOME"] = str(cfg_dir)
        elif isinstance(adapter, PiExecutor):
            materialized = materialize_pi_config(cfg_dir, job_model=job.get("model"), gateway=gateway)
            pi_bin = self.cfg.managed_bins.get("pi") or shutil.which("pi") or ""
            extra_path = f"{Path(pi_bin).parent}{os.pathsep}" if pi_bin else ""
            if gateway is not None:
                env = {"HOME": str(self.cfg.state_dir / "home"), "PATH": f"{extra_path}{os.defpath}", "LANG": "C.UTF-8", "PIVOT_MAGPIE_TOKEN": gateway[1]}
            env["PI_CODING_AGENT_DIR"] = str(cfg_dir)
        elif isinstance(adapter, CursorExecutor):
            materialized = {"servers": [], "mcp_env_keys": [], "skills": []}
        else:
            materialized = materialize_claude_config(cfg_dir, template_dir=self.cfg.template_dir, plugin_dir=plugin_dir, job_model=job.get("model"), equipment=equipment, skill_fetch=fetch, gateway=gateway)
            if gateway is not None:
                env = {"HOME": str(self.cfg.state_dir / "home"), "PATH": os.defpath, "LANG": "C.UTF-8"}
            env["CLAUDE_CONFIG_DIR"] = str(cfg_dir)
        guard_bin = ensure_boundary_guard_shims(self.cfg.state_dir / "guard_bin")
        env["PATH"] = f"{guard_bin}:{env.get('PATH', '')}"
        # MCP credential values come from the Worker, never from the envelope.
        missing = [key for key in materialized["mcp_env_keys"] if not env.get(key)]
        if missing:
            print(f"job={job['job_id']} mcp credentials not set on this machine: {', '.join(missing)}", flush=True)
        apply_git_boundary_config(env, external_approved=job.get("access") == "external")
        cmd = adapter.build_cmd(job, ws, config_dir=cfg_dir, plugin_dir=plugin_dir)
        return spawn_contained(cmd, cwd=str(ws), env=env), cmd, ws

    def _spawn(self, job: dict[str, Any], adapter: ExecutorAdapter) -> subprocess.Popen[str]:
        proc, cmd, ws = self._launch(job, adapter)
        # `pgid == pid` (own session). The record is what a later Worker checks before killing this group.
        child = JobChild(job_id=str(job["job_id"]), pgid=proc.pid, marker=Path(cmd[0]).name, workspace=str(ws))
        self.children.add(child)
        try:
            self.child_records.write(child)
        except OSError:
            kill_group_if_ours(child)
            self.children.discard(child.pgid)
            raise
        if not start_guardian(child):
            print(f"guardian unavailable for job={child.job_id} pgid={child.pgid}; layers 1/3/4 still apply", flush=True)
        return proc

    def _release_child(self, child: JobChild | None) -> None:
        """End of a Job: the whole group goes, and neither the record nor the guardian outlives it."""
        if child is None:
            return
        kill_group_if_ours(child)
        stop_guardian(child)
        self.children.discard(child.pgid)
        self.child_records.remove(child.job_id)

    def _send(self, job: dict[str, Any], lease: str, kind: str, summary: str, detail: dict[str, Any], *, question: str | None = None, artifacts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        if job.get("access") == "worktree":
            workspace = worktree_for(self.cfg.state_dir, job["job_id"])
            roots = (workspace, self.cfg.project_root, self.cfg.state_dir)
            summary, question = without_local_roots(summary, *roots), without_local_roots(question, *roots)
            detail = evidence_detail(detail, *roots)
        event = _make_event(job, kind, summary, detail, question=question, artifacts=artifacts,
                            session_id=detail.get("session_id"))
        if kind in FINAL_KINDS:
            ack = send_terminal(self.cfg, self.client, event, lease)
        else:
            ack = self.client.send_event(event, lease_token=lease)
        for c in ack.get("commands") or []:
            if c.get("kind") == "inject" and self.on_inject:
                self.on_inject(str((c.get("payload") or {}).get("text") or ""))
            else:
                self.handle_command(c)
        return ack

    def _stream(self, job: dict[str, Any], lease: str, adapter: ExecutorAdapter, proc: subprocess.Popen[str], watchdog: WatchdogMonitor, outbox: queue.Queue[Any], beat: _Heartbeat) -> tuple[ParsedOutput | None, dict[str, Any]]:
        """Forward progress while the heartbeat thread renews the lease; hold any final receipt for exit verification."""
        ack: dict[str, Any] = {}
        while not beat.halt.is_set():
            try:
                parsed = outbox.get(timeout=_POLL_S)
            except queue.Empty:
                continue
            if parsed is _END:
                return None, ack
            if isinstance(parsed, tuple):
                detail = {"headline": "解析器异常", "points": [], "risks": ["parser_error"]}
                return None, self._send(job, lease, "progress", f"解析器异常: {parsed[1]}", detail)
            if not parsed.summary and parsed.session_id:
                self._store_session(self.cfg.state_dir / "configs" / str(job["job_id"]), parsed.session_id)
                self._send(job, lease, "heartbeat", "心跳", {"session_id": parsed.session_id})
                continue  # persist session_id in job envelope without adding a noisy progress row
            warn = (watchdog.record_output(parsed.summary, parsed.detail, tool_name=parsed.tool_name, step_key=parsed.step_key)
                    if parsed.summary and parsed.kind not in FINAL_KINDS else None)
            if warn:
                risks = [warn, *([f"scope:{watchdog.last_scope_reason}"] if warn == 'watchdog:scope' and watchdog.last_scope_reason else [])]
                ack = self._send(job,lease,'progress',warn,{'headline':warn,'points':list(watchdog.recent_summaries),'risks':risks})
                if _is_refused(ack):
                    adapter.cancel(proc)
                    return None, ack
            if parsed.kind in FINAL_KINDS:
                return parsed, ack
            detail = {**parsed.detail, **({"session_id": parsed.session_id} if parsed.session_id else {})}
            ack = self._send(job, lease, parsed.kind, parsed.summary, detail, question=parsed.question)
            if _is_refused(ack):
                with self._cancel_lock:
                    adapter.cancel(proc)
                beat.halt.set()
                return None, ack
        return None, ack

    def _report(self, job: dict[str, Any], lease: str, final: ParsedOutput | None, rc: int, extra_artifacts: list[tuple[str, str, bytes]] | None,
                *, final_workspace: Path | None = None) -> dict[str, Any]:
        """Close the job only on a legal final receipt plus exit code 0; artifacts are uploaded after that check."""
        if final is None and rc == 0:
            detail = {"headline": "无终结回执", "points": [], "risks": ["missing_final_receipt"]}
            return self._send(job, lease, "terminal_failure", "进程以 exit=0 结束，但未收到合法终结回执", detail)
        if final is None:
            detail = {"headline": f"exit={rc} 无终结回执", "points": [], "risks": ["nonzero_exit", "missing_final_receipt"]}
            return self._send(job, lease, "transient_error", f"进程退出码 {rc} 非零且无终结回执", detail)
        if final.kind != "completed":
            return self._send(job, lease, final.kind, final.summary, final.detail, question=final.question)
        if rc != 0:
            detail = {"headline": f"exit={rc}", "points": [], "risks": ["nonzero_exit"]}
            return self._send(job, lease, "transient_error", f"退出码 {rc} 非零，完成回执不可信", detail)
        artifacts = list(extra_artifacts or [])
        if final.report.strip():
            # The ledger clips the summary to 180 chars; the full conclusion is the evidence the user reads.
            goal, report = str(job.get("goal") or ""), final.report
            if job.get("access") == "worktree":
                roots = (worktree_for(self.cfg.state_dir, job["job_id"]), self.cfg.project_root, self.cfg.state_dir)
                goal, report = without_local_roots(goal, *roots), without_local_roots(report, *roots)
            title = _report_title(report, goal)
            artifacts.append(("report", title, report.encode("utf-8")))
        refs = [self.client.upload_artifact(data, job_id=job["job_id"], lease_token=lease, kind=kind, title=title) for kind, title, data in artifacts]
        if final_workspace is not None and job.get("git_snapshot_paths"):
            # Snapshot the completed process's actual workspace. A refused or
            # failed capture can't turn into part of the ordinary report.
            try:
                from pivot_worker.git_evidence import capture

                if evidence := capture(job, final_workspace, self.cfg):
                    self.client.stage_git_snapshot(evidence, job=job, lease_token=lease)
            except (ImportError, OSError, RuntimeError, ValueError, subprocess.SubprocessError):
                print("Git evidence unavailable; ordinary receipt unchanged", flush=True)
        return submit_completion(self._send, self._refuse, job, lease, final, refs, artifacts)

    @staticmethod
    def _store_session(config_dir: Path, session_id: str) -> None:
        try:
            config_dir.mkdir(parents=True, exist_ok=True)
            (config_dir / "session_id").write_text(session_id, encoding="utf-8")
        except OSError:
            pass

    def _refuse(self, job: dict[str, Any], lease: str, headline: str, summary: str, risk: str, *, artifacts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """Close a leased Job this Worker will not or cannot run, with a reason the user can read."""
        detail = {"headline": headline, "points": [], "risks": [risk]}
        return self._send(job, lease, "terminal_failure", summary, detail, artifacts=artifacts)

    def _build_watchdog(self, job: dict[str, Any], access: str, files: tuple[Path, ...], child: Any) -> WatchdogMonitor:
        reference_paths = tuple(Path(path) for path in job.get("reference_files") or ())
        watchdog = WatchdogMonitor(
            silence_timeout_s=self.silence_timeout_s,
            limit_s=int(job.get("timeout_s") or 1800),
            attachment_files=files if access == "readonly" else (),
            reference_files=reference_paths,
            allow_readonly_paths=(access == "readonly" and not job.get("input_only_v1")),
            protected_roots=(self.cfg.state_dir.resolve(),),
        )
        watchdog.workspace = child.workspace if child else ""
        if job.get("grace"):
            watchdog.repeat_threshold, watchdog.silence_timeout_s = 8, watchdog.silence_timeout_s * 2
        return watchdog

    @staticmethod
    def _verified_final_workspace(child: Any, job: dict[str, Any]) -> Path | None:
        if not (child and job.get("git_snapshot_paths")):
            return None
        try:
            os.killpg(child.pgid, 0)
        except ProcessLookupError:
            return Path(child.workspace)
        except OSError:
            return None
        return None

    def execute_job(self, job: dict[str, Any], *, extra_artifacts: list[tuple[str, str, bytes]] | None = None) -> dict[str, Any]:
        lease = str(job.get("lease_token") or "")
        access = str(job.get("access") or "readonly")
        if self.cfg.readonly_only and access != "readonly":
            headline = f"本机 Worker 只接只读任务，该任务需要 {access} 权限的 Worker"
            return self._refuse(job, lease, headline, f"{headline}（access={access}）", "worker_readonly_only")
        try:
            job, adapter, files = self._prepare_job(job)
            proc = self._spawn(job, adapter)
        except WorkspaceBindingError:
            return self._refuse(job, lease, "未定位已登记的项目提交", "工作区与所选项目提交不匹配，未启动执行器。", "workspace_not_verified")
        except Exception as exc:  # noqa: BLE001 - a Job this Worker cannot start must close, not hang and not kill the host
            self.child_records.remove(str(job.get("job_id") or ""))
            headline, summary, risk = _startup_failure(exc)
            if risk == "executor_unavailable":
                import logging
                logging.getLogger(__name__).warning("worker startup failed (%s)", type(exc).__name__)
            return self._refuse(job, lease, headline, summary, risk)
        child = self.children.get(getattr(proc, "pid", None))
        watchdog = self._build_watchdog(job, access, files, child)
        outbox: queue.Queue[Any] = queue.Queue()
        cfg_dir = self.cfg.state_dir / "configs" / str(job["job_id"])
        threading.Thread(target=_pump_output, args=(adapter, proc, outbox, partial(self._store_session, cfg_dir)), daemon=True).start()
        beat = _Heartbeat(partial(self._send, job, lease), adapter, proc, watchdog, self.heartbeat_interval_s, self._cancel_lock)
        beat.start()
        try:
            if child:
                with self.io.lock:
                    self.io.running[job["job_id"]] = (proc, watchdog, job["fencing_token"])
                if job.get("schema") == "pivot.job/v2":
                    receipt = self._send(job, lease, "heartbeat", "心跳", {} if access == "worktree" else {"workspace_path": child.workspace})
                    if _is_refused(receipt):
                        return receipt
            final, ack = self._stream(job, lease, adapter, proc, watchdog, outbox, beat)
            if _is_refused(ack):
                return ack
            if beat.halt.is_set():
                return beat.refusal
            rc = _reap(proc, adapter)
            workspace = self._verified_final_workspace(child, job)
            if beat.halt.is_set():
                return beat.refusal
            return self._report(job, lease, final, rc, extra_artifacts, final_workspace=workspace)
        finally:
            beat.stop()
            if proc.poll() is None:
                adapter.cancel(proc)
            with suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=10)
            with self.io.lock:
                self.io.running.pop(job["job_id"], None)
            self._release_child(child)
