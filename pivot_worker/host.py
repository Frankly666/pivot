from __future__ import annotations
import os
import queue
import shutil
import signal
import subprocess
import threading
import time
from contextlib import suppress
from functools import partial
from pathlib import Path
from typing import Any, Callable
from pivot_worker.config import WorkerConfig, runtime_labels
from pivot_worker.pinned_repo import WorkspaceBindingError, evidence_detail, repo_inventory, without_local_roots
from pivot_worker import input_only
from pivot_worker.attachments import materialize_attachments
from pivot_worker.executors import (
    DEFAULT_READONLY_FALLBACK_MODEL, DEFAULT_READONLY_MODEL, FINAL_KINDS, ClaudeCodeExecutor, ExecutorAdapter, ParsedOutput, discover_executors, )
from pivot_worker.guardrails import apply_git_boundary_config, ensure_boundary_guard_shims, strip_control_plane_secrets
from pivot_worker.host_runtime import (
    _END, _Heartbeat, _POLL_S, _is_refused, _make_event, _pump_output, _reap, _report_title, _startup_failure, _verified_final_workspace, )
from pivot_worker.procguard import (
    ChildGroupRegistry, ChildRecordStore, JobChild, kill_group_if_ours, reap_orphans, spawn_contained, start_guardian, stop_guardian, )
from pivot_worker.protocol import WorkerHttpClient
from pivot_worker.receipt import replay_pending, send_terminal, submit_completion
from pivot_worker.terminal import TerminalManager
from pivot_worker.watchdog import WatchdogMonitor
from pivot_worker.workspace import materialize_claude_config, prepare_workspace, worktree_for
def snapshot(root: Path) -> dict[str, tuple[int, int]]:
    out: dict[str, tuple[int, int]] = {}
    for folder, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [name for name in dirs if name != ".git"]
        for name in files:
            path = Path(folder) / name
            with suppress(OSError):
                out[str(path.relative_to(root))] = ((stat := path.lstat()).st_mtime_ns, stat.st_size)
            if len(out) >= 2000:
                return out
    return out
class TerminalIO:
    def __init__(self, host: Any) -> None:
        self.host, self.running, self.holds, self.receipts = host, {}, {}, {}
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.loop, daemon=True, name="pivot-terminal-io")
    def start(self) -> None:
        if self.thread.ident is None:
            self.thread.start()
    def resume(self, tid: str) -> None:
        held = self.holds.pop(tid, None)
        if held:
            proc, watch = held
            if proc.poll() is None:
                with suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGCONT)
            watch.paused, watch.last_output_at = False, time.monotonic()
    def handle(self, command: dict[str, Any]) -> None:
        payload = command.get("payload", {})
        tid, jid, kind = payload.get("terminal_id"), payload.get("job_id"), command["kind"]
        manager = self.host.terminals
        if kind == "open_terminal" and tid not in manager.terminals:
            payload.update({"readonly_only": True} if self.host.cfg.readonly_only else {})
            running = self.running.get(jid)
            if payload.get("mode") == "pause" and payload.get("leased"):
                if not running or running[0].poll() is not None or running[2] != payload["fencing_token"]:
                    self.receipts[tid] = {"type": "error", "terminal_id": tid, "message": "作业已切换，请刷新"}
                    return
                os.killpg(running[0].pid, signal.SIGSTOP)
                running[1].paused = True
                self.holds[tid] = (running[0], running[1])
            manager.handle(command)
            term = manager.terminals.get(tid)
            term.before = snapshot(term.workspace) if getattr(term, "workspace", None) else self.resume(tid)
        elif kind in ("return_terminal", "close_terminal"):
            term = manager.terminals.get(tid)
            manager.handle({"kind": "close_terminal", "payload": payload})
            if kind == "return_terminal" and getattr(term, "workspace", None):
                after = snapshot(term.workspace)
                self.receipts[tid] = {"type": "returned", "terminal_id": tid, "paths": sorted(k for k in after.keys() | getattr(term, "before", {})
                                                       if after.get(k) != getattr(term, "before", {}).get(k))[:32]}
            self.resume(tid)
    def loop(self) -> None:
        manager, last, frames = self.host.terminals, time.monotonic(), []
        try:
            while not self.stop.is_set():
                try:
                    frames = frames or manager.frames() + list(self.receipts.values())
                    reply = self.host.client.sync_terminals(frames, manager.acks())
                    if reply is not None:
                        last, frames = time.monotonic(), []
                        self.receipts.clear()
                        for command in reply.get("commands", []):
                            self.handle(command)
                        for key in ("frames_in", "frames_out"):
                            manager.accept(reply.get(key, []))
                        for tid in list(manager.terminals):
                            if tid not in set(reply.get("live", manager.terminals)):
                                manager._close(tid)
                except Exception as exc:  # noqa: BLE001
                    if time.monotonic() - last > 5:
                        print("terminal sync delayed", type(exc).__name__, flush=True)
                    self.stop.wait(0.25)
                frames = manager.close_all() or [] if time.monotonic() - last > 15 else frames
                for tid in list(self.holds):
                    if tid not in manager.terminals:
                        self.resume(tid)
                self.stop.wait(0.04 if manager.terminals or self.receipts else 0.65)
        finally:
            manager.close_all()
            for tid in list(self.holds):
                self.resume(tid)
class WorkerHost:
    def __init__( self, cfg: WorkerConfig, *, client: WorkerHttpClient | None = None, executors: dict[str, ExecutorAdapter] | None = None,
        on_inject: Callable[[str], None] | None = None, ) -> None:
        self.cfg, self.client = cfg, client or WorkerHttpClient(cfg.server_url, cfg.worker_id, cfg.secret)
        self.executors, self.on_inject = executors or self._discover(cfg), on_inject
        self.heartbeat_interval_s, self.silence_timeout_s = cfg.heartbeat_interval_s, cfg.silence_timeout_s
        self._cancel_lock, self.child_records = threading.Lock(), ChildRecordStore(cfg.state_dir)
        self.children = ChildGroupRegistry(on_release=lambda child: self.child_records.remove(child.job_id))
        self.io = TerminalIO(self)
        self.terminals = TerminalManager(cfg.state_dir, self.children, self.child_records)
    @staticmethod
    def _discover(cfg: WorkerConfig) -> dict[str, ExecutorAdapter]:
        from pivot_worker.acp_executor import AcpExecutor
        from pivot_worker.cli_adapters import CodexExecutor, CursorExecutor, PiExecutor
        found = discover_executors([cfg.state_dir / 'executors'])
        model_kw = { 'model_map': cfg.model_map, 'readonly_model': cfg.readonly_model or DEFAULT_READONLY_MODEL,
            'fallback_model': cfg.fallback_model or DEFAULT_READONLY_FALLBACK_MODEL, }
        if isinstance(found.get('claude-code'), ClaudeCodeExecutor):
            model_kw['fallback_model'] = '' if cfg.managed_gateway_url else model_kw['fallback_model']
            found['claude-code'] = ClaudeCodeExecutor(binary=cfg.managed_claude_bin or cfg.managed_bins.get('claude-code', ''), **model_kw)
        for name, cls, kwargs in ( ("codex", CodexExecutor, {"readonly_model": model_kw["readonly_model"]}),
            ("pi", PiExecutor, {"readonly_model": model_kw["readonly_model"]}), ("cursor", CursorExecutor, {}), ):
            if cfg.managed_bins.get(name) or isinstance(found.get(name), cls):
                found[name] = cls(binary=cfg.managed_bins.get(name, ''), **kwargs)
        for name, adapter in list(found.items()):
            if isinstance(adapter, AcpExecutor) and cfg.managed_bins.get(name):
                found[name] = AcpExecutor(adapter.spec, binary=cfg.managed_bins[name])
        return {name: found[name] for name in cfg.enabled_executors if name in found and name != 'fake'}
    def executor_inventory(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for name, ex in sorted(self.executors.items()):
            meta = ex.probe()
            caps = [k for k, v in vars(meta.capabilities).items() if v]
            out.append({'name': meta.name, 'version': meta.version, 'capabilities': caps, 'attachment_input': meta.capabilities.attachments})
        return out
    def run_once(self, *, wait_s: int=0) -> bool:
        self.io.start()
        replay_pending(self.cfg, self.client)
        return bool((job := self._claim(wait_s)) and ([self.handle_command(cmd) for cmd in job.get('commands') or []], self.execute_job(job), True)[-1])
    def _claim(self, wait_s: int) -> dict[str, Any] | None:
        labels = runtime_labels(self.cfg.labels)
        if labels['os'] == 'unsupported':
            return None
        linux = labels['os'] == 'linux' and (not self.cfg.managed_gateway_url)
        inventory = self.executor_inventory()
        darwin_resume = labels['os'] == 'darwin' and any((x['name'] == 'claude-code' and x['version'] != 'unavailable' for x in inventory))
        caps = { 'terminal': linux or darwin_resume, 'readonly_only': self.cfg.readonly_only, 'input_only_v1': linux
            and type(self.executors.get('claude-code')) is ClaudeCodeExecutor, }
        supports_coding = ( linux and not self.cfg.readonly_only and labels.get('git')
            and any(x['name'] == 'claude-code' and x['version'] != 'unavailable' for x in inventory) )
        repos = repo_inventory(self.cfg.project_root, self.cfg.projects) if supports_coding else {}
        if repos:
            caps['pinned_repo_v1'] = True
        try:
            return self.client.claim(
                free_slots=1, labels=labels, executors=inventory, wait_s=wait_s, capabilities=caps, **{'pinned_repos': repos} if repos else {}, )
        except TypeError:
            return self.client.claim(free_slots=1, labels=labels, executors=self.executor_inventory(), wait_s=wait_s)
    def handle_command(self, command: dict[str, Any]) -> None:
        if ( not self.cfg.managed_gateway_url or command.get('kind') == 'close_terminal' or (
                command.get('kind') == 'open_terminal' and (command.get('payload') or {}).get('mode') == 'resume' ) ):
            self.terminals.handle(command)
    def _prepare_job(self, job: dict[str, Any]) -> tuple[dict[str, Any], ExecutorAdapter, tuple[Path, ...]]:
        ex_name = str(job.get('executor') or '')
        if self.cfg.managed_gateway_url and ex_name != 'cursor':
            model = job.get('model')
            if not isinstance(model, str) or '/' not in model or model.startswith('-') or any((c.isspace() for c in model)):
                raise RuntimeError('managed Worker needs the dispatched gateway model id')
        adapter = self.executors.get(ex_name)
        if adapter is None:
            raise RuntimeError(f'no matching executor capability for job: {ex_name!r}')
        if any((key in job for key in ('attachment_files', 'attachment_dir', 'reference_files', 'reference_dir'))):
            raise RuntimeError('attachment or reference paths must come from this Worker')
        if 'input_only_v1' in job:
            if self.cfg.managed_gateway_url:
                raise RuntimeError('managed Worker does not offer input-only isolation')
            input_only.validate(job, adapter)
        if job.get('attachments') and (not adapter.probe().capabilities.attachments):
            raise RuntimeError(f'executor does not support attachment handoff: {ex_name}')
        from pivot_worker.references import with_sources
        job = with_sources(self.client, job, self.cfg.state_dir)
        files = materialize_attachments(self.client, job, self.cfg.state_dir)
        if files:
            job = {**job, 'attachment_dir': str(files[0].parent)}
            if (job.get('access') or 'readonly') == 'readonly' and isinstance(adapter, ClaudeCodeExecutor):
                job['attachment_files'] = tuple(map(str, files))
        reference_files = tuple((Path(path) for path in job.get('reference_files') or ()))
        return (job, adapter, files + reference_files)
    def reap_orphans(self) -> list[dict[str, Any]]:
        return reap_orphans(self.child_records, log=lambda line: print(line, flush=True))
    def kill_children(self) -> None:
        self.io.stop.set(), self.terminals.close_all(), self.children.kill_all()
    def _launch(self, job, adapter):
        from pivot_worker.acp_executor import AcpExecutor
        from pivot_worker.cli_adapters import CodexExecutor, CursorExecutor, PiExecutor, find_worker_cli, materialize_codex_config, materialize_pi_config
        if 'input_only_v1' in job:
            return input_only.launch(job, adapter, self.cfg.state_dir, spawn_contained)
        ws = prepare_workspace(job, self.cfg.state_dir, project_root=self.cfg.project_root, projects=self.cfg.projects)
        plugin_info = job.get('plugin') or {}
        plugin_dir = self.client.ensure_plugin_cached( str(plugin_info.get('name') or ''), str(plugin_info.get('sha256') or ''),
            str(plugin_info.get('bundle_uri') or ''), self.cfg.state_dir / 'plugins', )
        equipment = list(job.get('equipment') or [])
        cfg_dir = self.cfg.state_dir / 'configs' / str(job['job_id'])
        fetch = getattr(self.client, 'fetch_skill', None)
        gateway = None
        if self.cfg.managed_gateway_url:
            token = os.environ.get('PIVOT_MAGPIE_TOKEN')
            if not token and (not isinstance(adapter, CursorExecutor)):
                raise RuntimeError('managed Worker needs its configured Magpie authorization')
            if token:
                gateway = (self.cfg.managed_gateway_url, token)
        else:
            from pivot_worker.config import gateway_defaults
            gw_url, gw_tok = gateway_defaults()
            if gw_url and gw_tok:
                gateway = (gw_url, gw_tok)
        env = dict(os.environ)
        strip_control_plane_secrets(env)
        if isinstance(adapter, AcpExecutor):
            cfg_dir.mkdir(parents=True, exist_ok=True)
            materialized: dict[str, Any] = {'servers': [], 'mcp_env_keys': [], 'skills': []}
            if gateway is not None:
                env.update(adapter.gateway_env_for(gateway[0], gateway[1]))
            kind = 'acp'
        else:
            kind = next((name for name, cls in (("codex", CodexExecutor), ("pi", PiExecutor), ("cursor", CursorExecutor)) if isinstance(adapter, cls)), "claude")
            builders = { 'codex': lambda: materialize_codex_config( cfg_dir, job_model=job.get('model'), gateway=gateway ), 'pi': lambda: materialize_pi_config(
                    cfg_dir, job_model=job.get('model'), gateway=gateway ), 'cursor': lambda: {
                    'servers': [], 'mcp_env_keys': [], 'skills': [], }, 'claude': lambda: materialize_claude_config( cfg_dir,
                    template_dir=self.cfg.template_dir, plugin_dir=plugin_dir, job_model=job.get('model'), equipment=equipment, skill_fetch=fetch, gateway=gateway,
                ), }
            materialized = builders[kind]()
            if self.cfg.managed_gateway_url and gateway is not None and kind != "cursor":
                extra = f"{Path(self.cfg.managed_bins.get('pi') or find_worker_cli('pi') or '').parent}{os.pathsep}" if kind == "pi" else ""
                env = { 'HOME': str(self.cfg.state_dir / 'home'), 'PATH': f'{extra}{os.defpath}', 'LANG': 'C.UTF-8', **(
                        {'CODEX_API_KEY': gateway[1]} if kind == 'codex' else {'PIVOT_MAGPIE_TOKEN': gateway[1]} if kind == 'pi' else {} ), }
            elif gateway is not None and kind == 'codex':
                env['CODEX_API_KEY'] = gateway[1]
            elif gateway is not None and kind == 'pi':
                env['PIVOT_MAGPIE_TOKEN'] = gateway[1]
            env.update({{"codex": "CODEX_HOME", "pi": "PI_CODING_AGENT_DIR", "claude": "CLAUDE_CONFIG_DIR"}[kind]: str(cfg_dir)} if kind != "cursor" else {})
        guard_bin = ensure_boundary_guard_shims(self.cfg.state_dir / 'guard_bin')
        env['PATH'] = f"{guard_bin}:{env.get('PATH', '')}"
        missing = [key for key in materialized['mcp_env_keys'] if not env.get(key)]
        if missing:
            print(f"job={job['job_id']} mcp credentials not set on this machine: {', '.join(missing)}", flush=True)
        apply_git_boundary_config(env, external_approved=job.get('access') == 'external')
        cmd = adapter.build_cmd(job, ws, config_dir=cfg_dir, plugin_dir=plugin_dir)
        return (spawn_contained(cmd, cwd=str(ws), env=env), cmd, ws)
    def _spawn(self, job: dict[str, Any], adapter: ExecutorAdapter) -> subprocess.Popen[str]:
        proc, cmd, ws = self._launch(job, adapter)
        child = JobChild(job_id=str(job['job_id']), pgid=proc.pid, marker=Path(cmd[0]).name, workspace=str(ws))
        self.children.add(child)
        try:
            self.child_records.write(child)
        except OSError:
            kill_group_if_ours(child)
            self.children.discard(child.pgid)
            raise
        if not start_guardian(child):
            print(f'guardian unavailable for job={child.job_id} pgid={child.pgid}; layers 1/3/4 still apply', flush=True)
        return proc
    def _release_child(self, child: JobChild | None) -> None:
        if child:
            kill_group_if_ours(child), stop_guardian(child)
            self.children.discard(child.pgid), self.child_records.remove(child.job_id)
    def _send( self, job: dict[str, Any], lease: str, kind: str, summary: str, detail: dict[str, Any], *, question: str | None = None,
        artifacts: list[dict[str, Any]] | None = None, ) -> dict[str, Any]:
        if job.get('access') == 'worktree':
            workspace = worktree_for(self.cfg.state_dir, job['job_id'])
            roots = (workspace, self.cfg.project_root, self.cfg.state_dir)
            summary, question = (without_local_roots(summary, *roots), without_local_roots(question, *roots))
            detail = evidence_detail(detail, *roots)
        event = _make_event(job, kind, summary, detail, question=question, artifacts=artifacts, session_id=detail.get('session_id'))
        if kind in FINAL_KINDS:
            ack = send_terminal(self.cfg, self.client, event, lease)
        else:
            ack = self.client.send_event(event, lease_token=lease)
        for c in ack.get('commands') or []:
            if c.get('kind') == 'inject' and self.on_inject:
                self.on_inject(str((c.get('payload') or {}).get('text') or ''))
            else:
                self.handle_command(c)
        return ack
    def _stream( self, job: dict[str, Any], lease: str, adapter: ExecutorAdapter, proc: subprocess.Popen[str], watchdog: WatchdogMonitor,
        outbox: queue.Queue[Any], beat: _Heartbeat, ) -> tuple[ParsedOutput | None, dict[str, Any]]:
        ack: dict[str, Any] = {}
        while not beat.halt.is_set():
            try:
                parsed = outbox.get(timeout=_POLL_S)
            except queue.Empty:
                continue
            if parsed is _END:
                return (None, ack)
            if isinstance(parsed, tuple):
                detail = {'headline': '解析器异常', 'points': [], 'risks': ['parser_error']}
                return (None, self._send(job, lease, 'progress', f'解析器异常: {parsed[1]}', detail))
            if not parsed.summary and parsed.session_id:
                self._store_session(self.cfg.state_dir / 'configs' / str(job['job_id']), parsed.session_id)
                self._send(job, lease, 'heartbeat', '心跳', {'session_id': parsed.session_id})
                continue
            warn = ( watchdog.record_output( parsed.summary, parsed.detail, tool_name=parsed.tool_name, step_key=parsed.step_key, )
                if parsed.summary and parsed.kind not in FINAL_KINDS else None )
            if warn:
                risks = [warn, *([f'scope:{watchdog.last_scope_reason}'] if warn == 'watchdog:scope' and watchdog.last_scope_reason else [])]
                ack = self._send(job, lease, 'progress', warn, {'headline': warn, 'points': list(watchdog.recent_summaries), 'risks': risks})
                if _is_refused(ack):
                    adapter.cancel(proc)
                    return (None, ack)
            if parsed.kind in FINAL_KINDS:
                return (parsed, ack)
            detail = {**parsed.detail, **({'session_id': parsed.session_id} if parsed.session_id else {})}
            ack = self._send(job, lease, parsed.kind, parsed.summary, detail, question=parsed.question)
            if _is_refused(ack):
                with self._cancel_lock:
                    adapter.cancel(proc)
                beat.halt.set()
                return (None, ack)
        return (None, ack)
    def _report( self, job: dict[str, Any], lease: str, final: ParsedOutput | None, rc: int, extra_artifacts: list[tuple[str, str, bytes]] | None,
        *, final_workspace: Path | None = None, ) -> dict[str, Any]:
        if final is None and rc == 0:
            detail = {'headline': '无终结回执', 'points': [], 'risks': ['missing_final_receipt']}
            return self._send(job, lease, 'terminal_failure', '进程以 exit=0 结束，但未收到合法终结回执', detail)
        if final is None:
            detail = {'headline': f'exit={rc} 无终结回执', 'points': [], 'risks': ['nonzero_exit', 'missing_final_receipt']}
            return self._send(job, lease, 'transient_error', f'进程退出码 {rc} 非零且无终结回执', detail)
        if final.kind != 'completed':
            return self._send(job, lease, final.kind, final.summary, final.detail, question=final.question)
        if rc != 0:
            detail = {'headline': f'exit={rc}', 'points': [], 'risks': ['nonzero_exit']}
            return self._send(job, lease, 'transient_error', f'退出码 {rc} 非零，完成回执不可信', detail)
        artifacts = list(extra_artifacts or [])
        if final.report.strip():
            goal, report = (str(job.get('goal') or ''), final.report)
            if job.get('access') == 'worktree':
                roots = (worktree_for(self.cfg.state_dir, job['job_id']), self.cfg.project_root, self.cfg.state_dir)
                goal, report = (without_local_roots(goal, *roots), without_local_roots(report, *roots))
            title = _report_title(report, goal)
            artifacts.append(('report', title, report.encode('utf-8')))
        refs = [self.client.upload_artifact(data, job_id=job['job_id'], lease_token=lease, kind=kind, title=title) for kind, title, data in artifacts]
        if final_workspace is not None and job.get('git_snapshot_paths'):
            try:
                from pivot_worker.git_evidence import capture
                if (evidence := capture(job, final_workspace, self.cfg)):
                    self.client.stage_git_snapshot(evidence, job=job, lease_token=lease)
            except (ImportError, OSError, RuntimeError, ValueError, subprocess.SubprocessError):
                print('Git evidence unavailable; ordinary receipt unchanged', flush=True)
        return submit_completion(self._send, self._refuse, job, lease, final, refs, artifacts)
    @staticmethod
    def _store_session(config_dir: Path, session_id: str) -> None:
        try:
            config_dir.mkdir(parents=True, exist_ok=True)
            (config_dir / 'session_id').write_text(session_id, encoding='utf-8')
        except OSError:
            pass
    def _refuse( self, job: dict[str, Any], lease: str, headline: str, summary: str, risk: str, *, artifacts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        return self._send(job, lease, 'terminal_failure', summary, {'headline': headline, 'points': [], 'risks': [risk]}, artifacts=artifacts)
    def _build_watchdog(self, job: dict[str, Any], access: str, files: tuple[Path, ...], child: Any) -> WatchdogMonitor:
        reference_paths = tuple((Path(path) for path in job.get('reference_files') or ()))
        watchdog = WatchdogMonitor( silence_timeout_s=self.silence_timeout_s, limit_s=int(job.get('timeout_s') or 1800),
            attachment_files=files if access == 'readonly' else (), reference_files=reference_paths,
            allow_readonly_paths=access == 'readonly' and not job.get('input_only_v1'), protected_roots=(self.cfg.state_dir.resolve(),), )
        watchdog.workspace = child.workspace if child else ''
        if job.get('grace'):
            watchdog.repeat_threshold, watchdog.silence_timeout_s = (8, watchdog.silence_timeout_s * 2)
        return watchdog
    def execute_job(self, job: dict[str, Any], *, extra_artifacts: list[tuple[str, str, bytes]] | None=None) -> dict[str, Any]:
        lease = str(job.get('lease_token') or '')
        access = str(job.get('access') or 'readonly')
        if self.cfg.readonly_only and access != 'readonly':
            headline = f'本机 Worker 只接只读任务，该任务需要 {access} 权限的 Worker'
            return self._refuse(job, lease, headline, f'{headline}（access={access}）', 'worker_readonly_only')
        try:
            job, adapter, files = self._prepare_job(job)
            proc = self._spawn(job, adapter)
        except WorkspaceBindingError:
            return self._refuse(job, lease, '未定位已登记的项目提交', '工作区与所选项目提交不匹配，未启动执行器。', 'workspace_not_verified')
        except Exception as exc:
            self.child_records.remove(str(job.get('job_id') or ''))
            headline, summary, risk = _startup_failure(exc)
            if risk == 'executor_unavailable':
                import logging
                logging.getLogger(__name__).warning('worker startup failed (%s)', type(exc).__name__)
            return self._refuse(job, lease, headline, summary, risk)
        child = self.children.get(getattr(proc, 'pid', None))
        watchdog = self._build_watchdog(job, access, files, child)
        outbox: queue.Queue[Any] = queue.Queue()
        cfg_dir = self.cfg.state_dir / 'configs' / str(job['job_id'])
        threading.Thread(target=_pump_output, args=(adapter, proc, outbox, partial(self._store_session, cfg_dir)), daemon=True).start()
        beat = _Heartbeat(partial(self._send, job, lease), adapter, proc, watchdog, self.heartbeat_interval_s, self._cancel_lock)
        beat.start()
        try:
            if child:
                self.io.running[job['job_id']] = (proc, watchdog, job['fencing_token'])
                if job.get('schema') == 'pivot.job/v2':
                    receipt = self._send(job, lease, 'heartbeat', '心跳', {} if access == 'worktree' else {'workspace_path': child.workspace})
                    if _is_refused(receipt):
                        return receipt
            final, ack = self._stream(job, lease, adapter, proc, watchdog, outbox, beat)
            if _is_refused(ack):
                return ack
            if beat.halt.is_set():
                return beat.refusal
            rc = _reap(proc, adapter)
            workspace = _verified_final_workspace(child, job)
            if beat.halt.is_set():
                return beat.refusal
            return self._report(job, lease, final, rc, extra_artifacts, final_workspace=workspace)
        finally:
            beat.stop()
            if proc.poll() is None:
                adapter.cancel(proc)
            with suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=10)
            self.io.running.pop(job['job_id'], None)
            self._release_child(child)
