import { isCloud, isIntranetHttp } from './cloud'
import type { CapabilityView, CapabilityWrite, Kind } from '../contracts/capabilities'
import type { PluginCatalogDto } from '../contracts/api'
import type { ToolboxSource } from '../contracts/toolbox'
import type { ImportedWorkflow } from '../contracts/workflow'
import { uid } from './ids'
import type { AttachmentDto, LocalSetupResultDto, ConsoleDto, DecisionChoice, ExecutorProfileDto, ExecutorProfileRequest, ExecutorProfilesDto, JoinCodeCreatedDto, JoinCodeRevokeDto, JoinCodeViewDto, MessageDto, MessageReceiptDto, MessageSubmissionDto, SettingsDto, SnapshotDto, TaskDetailDto, TerminalSessionDto, WalkerDto, WorkerNodeDto, WorkItemDto } from '../contracts/api'
import { STREAM_STALE_MS } from './reconnect'
import { TurnLookupActivityState } from './turnLookupActivity'
import type { ScheduleAction, ScheduleDraft, SchedulePlan, ScheduleRun } from '../contracts/schedules'

declare const __PIVOT_API_BASE__: string | undefined

export function resolveApiBase(): string {
  if (isCloud()) return '/pivot2/api/v1'
  const envBase = (import.meta.env?.VITE_PIVOT_API_BASE as string | undefined) || ''
  if (envBase) return envBase.replace(/\/$/, '')
  if (typeof __PIVOT_API_BASE__ !== 'undefined' && __PIVOT_API_BASE__) return __PIVOT_API_BASE__
  return '/api/v1'
}

async function errorMessage(res: Response): Promise<string> {
  let message = `HTTP ${res.status}`
  try {
    const body = await res.json() as { detail?: unknown }
    if (typeof body.detail === 'string' && body.detail.trim()) message = body.detail.trim()
    else if (Array.isArray(body.detail)) {
      const parts = body.detail.map((item) => {
        if (typeof item === 'string') return item
        if (item && typeof item === 'object' && 'msg' in item) return String((item as { msg: unknown }).msg)
        return ''
      }).filter(Boolean)
      if (parts.length) message = parts.join('；')
    }
  } catch { /* non-JSON upstream error */ }
  if (message === 'Not Found' || message === 'not found') {
    message = '未找到对应接口或资源，请确认控制面已更新后重试'
  }
  return message
}

export class TransportError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = 'TransportError'
  }
}

export interface StreamHandlers {
  readonly onMessage: (msg: Record<string, unknown>) => void
  readonly onWorkItem: (item: WorkItemDto) => void
  readonly onGate: (gate: Record<string, unknown>) => void
  readonly onTurn: (turn: Record<string, unknown>) => void
  readonly onRuntime: (rt: Record<string, unknown>) => void
  readonly onHeartbeat: (payload?: Record<string, unknown>) => void
  readonly onCursor?: (cursor: number) => void
  readonly onDisconnect: (info: StreamDisconnect) => void
}

export interface StreamDisconnect {
  readonly reason: 'stream' | 'stale' | 'resync'
  readonly status: number | null
  readonly cursor: number
}

/** `ActionResult` of the generic action endpoint: the fresh card (with recomputed `actions`) and, for a followup, the created task. */
export interface TaskActionResultDto {
  readonly task: WorkItemDto
  readonly created_task?: WorkItemDto | null
}

import type { FeedbackItem, FeedbackSubmission } from '../contracts/feedback'
import type { DraftRequest } from './capabilityDraft'
import type { Thread, Question, AgentProbe } from '../contracts/daily'

export interface NavigationOrder {
  revision: number
  order: string[]
}

export class KernelTransport {
  readonly workLookupActivity = new TurnLookupActivityState()

  navigation(signal?: AbortSignal) {
    return this.req<NavigationOrder>('/user/navigation', { signal, cache: 'no-store' })
  }

  setNavigation(value: NavigationOrder) {
    return this.req<NavigationOrder>('/user/navigation', {
      method: 'PUT', body: JSON.stringify(value), signal: AbortSignal.timeout(8000),
    })
  }

  submitFeedback(device: string, submission: FeedbackSubmission, signal?: AbortSignal) {
    return this.req<{ id: string }>('/user/feedback', {
      method: 'POST', headers: { 'X-Feedback-Device': device }, body: JSON.stringify(submission), signal,
    })
  }

  feedbackHistory(device: string, offset: number, signal: AbortSignal) {
    return this.req<FeedbackItem[]>('/user/feedback?offset=' + offset, {
      headers: { 'X-Feedback-Device': device }, signal, cache: 'no-store',
    })
  }

  async feedbackImage(device: string, id: string, index: number, signal: AbortSignal) {
    const path = '/user/feedback/' + encodeURIComponent(id) + '/images/' + index
    const res = await fetch(this.base + path, { headers: { 'X-Feedback-Device': device }, signal, cache: 'no-store' })
    if (!res.ok) throw new TransportError(await errorMessage(res), res.status)
    return res.blob()
  }

  probeAgents(signal?: AbortSignal) {
    return this.req<Record<string,AgentProbe>>('/user/executor-detection', { signal })
  }

  threads(signal?: AbortSignal) {
    return this.req<Thread[]>('/user/daily', { signal })
  }

  conversation(id: string, signal?: AbortSignal) {
    return this.req<MessageDto[]>('/user/daily/' + encodeURIComponent(id), { signal })
  }

  ask(id: string, body: Question) {
    return this.req<MessageDto>('/user/daily/' + encodeURIComponent(id), { method: 'POST', body: JSON.stringify(body) })
  }

  stopDaily(id: string, turn: string) {
    return this.req('/user/daily/' + encodeURIComponent(id) + '/stop?turn_id=' + encodeURIComponent(turn), { method: 'POST' })
  }

  followDaily(id: string, refresh: () => void, delta: (turn: string,text: string) => void, offline: () => void) {
    const source = new EventSource(this.base + '/user/daily/' + encodeURIComponent(id) + '/stream')
    source.onopen = refresh
    source.onerror = offline
    for (const name of ['turn','message','resync_required']) source.addEventListener(name,refresh)
    source.addEventListener('daily_text', event => {
      const data = JSON.parse((event as MessageEvent).data)
      delta(data.turn_id,data.text)
    })
    return () => source.close()
  }

  private epoch?: string
  readonly base: string
  constructor(base = resolveApiBase()) {
    this.base = base
  }

  private async req<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await fetch(`${this.base}${path}`, {
      ...init,
      headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    })
    if (!res.ok) throw new TransportError(await errorMessage(res), res.status)
    return (await res.json()) as T
  }

  /** Raw bytes of an artifact (`/artifacts/{sha256}`); the caller decides how to read and truncate them. */
  async fetchArtifact(sha256: string, signal?: AbortSignal): Promise<ArrayBuffer> {
    const res = await fetch(`${this.base}/user/artifacts/${encodeURIComponent(sha256)}`, { signal })
    if (!res.ok) throw new TransportError(await errorMessage(res), res.status)
    return await res.arrayBuffer()
  }

  /** One task with its ledger events and gates. */
  fetchTaskDetail(taskId: string, signal?: AbortSignal): Promise<TaskDetailDto> {
    return this.req<TaskDetailDto>(`/user/tasks/${encodeURIComponent(taskId)}`, { signal, cache: 'no-store' })
  }

  scheduleUnread(signal: AbortSignal) {
    return this.req<{ unread_count: number }>('/user/schedules/unread', { mode: 'same-origin', cache: 'no-store', signal })
  }

  schedules(signal: AbortSignal) {
    return this.req<{ items: SchedulePlan[]; server_now: string }>('/user/schedules', { mode: 'same-origin', cache: 'no-store', signal })
  }

  scheduleRuns(id: string, signal: AbortSignal, before?: string) {
    const cursor = before ? '?before=' + encodeURIComponent(before) : ''
    return this.req<{ items: ScheduleRun[]; has_more: boolean }>('/user/schedules/' + encodeURIComponent(id) + '/runs' + cursor, {
      mode: 'same-origin', cache: 'no-store', signal,
    })
  }

  previewSchedule(draft: ScheduleDraft, signal: AbortSignal) {
    return this.req<{ next_runs: string[] }>('/user/schedules/preview', {
      mode: 'same-origin', method: 'POST', body: JSON.stringify(draft), signal,
    })
  }

  saveSchedule(draft: ScheduleDraft, request_id: string, signal: AbortSignal, plan?: SchedulePlan) {
    const path = plan ? '/user/schedules/' + encodeURIComponent(plan.id) : '/user/schedules'
    return this.req<SchedulePlan>(path, { mode: 'same-origin', method: plan ? 'PUT' : 'POST', signal,
      body: JSON.stringify({ request_id, draft, version: plan?.version }) })
  }

  scheduleAction(plan: SchedulePlan, action: ScheduleAction, request_id: string, signal: AbortSignal) {
    return this.req<SchedulePlan>('/user/schedules/' + encodeURIComponent(plan.id) + '/' + action, {
      mode: 'same-origin', method: 'POST', signal, body: JSON.stringify({
        request_id, version: plan.version, through_run_id: action === 'read' ? plan.last_run?.id : undefined,
      }),
    })
  }

  fetchWorkbench(): Promise<ConsoleDto> {
    return this.req<ConsoleDto>('/user/workbench')
  }

  fetchWorkers(signal?: AbortSignal): Promise<readonly WorkerNodeDto[]> {
    return this.req('/user/workers', { signal })
  }

  fetchSnapshot(): Promise<SnapshotDto> {
    return this.req<SnapshotDto>('/user/snapshot')
  }

  /** `GET /user/messages`: the same `MessageDto` shape as `snapshot.messages`,
   * including an assistant's first `{"kind":"reasoning","text":...,"duration_ms":...}`
   * block when the model stream really gave thinking. */
  fetchMessages(signal?: AbortSignal, taskId?: string): Promise<readonly MessageDto[]> {
    const query = taskId ? '?task_id=' + encodeURIComponent(taskId) : ''
    return this.req<readonly MessageDto[]>('/user/messages' + query, { signal, cache: 'no-store' })
  }

  fetchSettings(refreshModels = false): Promise<SettingsDto> {
    return this.req<SettingsDto>(`/user/settings${refreshModels ? '?refresh_models=true' : ''}`)
  }

  saveModel(model: string): Promise<SettingsDto> {
    return this.req<SettingsDto>('/user/settings', { method: 'PUT', body: JSON.stringify({ model }) })
  }

  capabilityDraft: DraftRequest = (action, body, commandId) => {
    const intranet = isCloud() && isIntranetHttp()
    if (isCloud() && (!intranet || this.base !== '/pivot2/api/v1' || !commandId)) {
      return Promise.reject(new Error('请从本机或受保护的内网主人工作台进入。'))
    }
    return this.req('/user/capability-drafts/' + action, {
      method: 'POST', body, mode: 'same-origin', redirect: 'error', cache: 'no-store',
      headers: intranet && commandId ? { 'X-Pivot-Intent': 'cloud', 'X-Command-Id': commandId } : undefined,
    })
  }

  sendMessage(submission: MessageSubmissionDto): Promise<MessageReceiptDto> {
    return this.req('/user/messages', { method: 'POST', body: JSON.stringify(submission) })
  }

  uploadAttachment(file: Blob, name: string, signal?: AbortSignal, thread?: string): Promise<AttachmentDto> {
    return this.req(thread ? '/user/daily/' + encodeURIComponent(thread) + '/attachments' : '/user/attachments', { method: 'POST', body: file, signal, headers: { 'Content-Type': 'application/octet-stream', 'X-Attachment-Name': encodeURIComponent(name) } })
  }

  attachmentPreview(handle: string): string {
    return `${this.base}/user/attachments/${encodeURIComponent(handle)}`
  }

  /** Sole href resolver: backend-root-relative `/api/v1/...` paths are rebased onto this.base; absolute URLs pass through. */
  resolveHref(href: string): string {
    if (/^[a-z][a-z0-9+.-]*:/i.test(href) || href.startsWith('//')) return href
    const withoutOrigin = href.startsWith('/api/v1') ? href.slice('/api/v1'.length) : href
    if (!withoutOrigin.startsWith('/')) return href
    return `${this.base}${withoutOrigin}`
  }

  /** Sole WebSocket boundary: rebase the backend-root-relative ticket URL onto this.base, then ws(s). */
  terminalSocket(session: TerminalSessionDto): WebSocket {
    const href = this.resolveHref(session.ws_url)
    if (/^wss?:/i.test(href)) return new WebSocket(href)
    const url = new URL(href, window.location.href)
    return new WebSocket(`${url.protocol === 'https:' ? 'wss:' : 'ws:'}//${url.host}${url.pathname}${url.search}`)
  }

  fetchTaskGitSnapshots(taskId: string, signal?: AbortSignal): Promise<unknown> {
    return this.req(`/user/tasks/${encodeURIComponent(taskId)}/git-snapshots?line_counts=1`,
      { method: 'GET', mode: 'same-origin', cache: 'no-store', signal })
  }

  fetchTaskGitFile(taskId: string, snapshot: string, file: string, signal?: AbortSignal): Promise<unknown> {
    return this.req(`/user/tasks/${encodeURIComponent(taskId)}/git-snapshots/${encodeURIComponent(snapshot)}/files/${encodeURIComponent(file)}`,
      { method: 'GET', mode: 'same-origin', cache: 'no-store', signal })
  }

  fetchWalkers(taskId: string, signal?: AbortSignal): Promise<readonly WalkerDto[]> {
    return this.req<WalkerDto[]>(`/user/tasks/${encodeURIComponent(taskId)}/walkers`, { signal })
  }

  openTerminal(taskId: string, target: { job_id: string; worker_id: string | null; mode?: string }, reissue?: string): Promise<TerminalSessionDto> {
    return this.req<TerminalSessionDto>(`/user/tasks/${encodeURIComponent(taskId)}/terminals`, {
      method: 'POST',
      body: JSON.stringify({ job_id: target.job_id, worker_id: target.worker_id, mode: target.mode, ...(reissue ? { reissue } : {}) }),
    })
  }

  returnTerminal(id: string, note: string) {
    return this.req<{ returned: boolean }>(`/user/terminals/${encodeURIComponent(id)}/return`, {
      method: 'POST', body: JSON.stringify({ note }),
    })
  }

  closeTerminal(terminalId: string): Promise<unknown> {
    return this.req(`/user/terminals/${encodeURIComponent(terminalId)}`, { method: 'DELETE' })
  }

  stopTurn(turnId: string): Promise<{ turn_id: string; status: MessageReceiptDto['status']; aborted: boolean }> {
    return this.req(`/user/turns/abort?turn_id=${encodeURIComponent(turnId)}`, { method: 'POST' })
  }

  resolveGate(gateId: string, decisionId: string, decision: DecisionChoice, text?: string): Promise<unknown> {
    return this.req(`/user/gates/${gateId}/resolve`, {
      method: 'POST',
      body: JSON.stringify({ decision_id: decisionId, decision, text: text ?? null }),
    })
  }

  cancelWorkItem(id: string, commandId: string): Promise<unknown> {
    return this.req(`/user/tasks/${id}/cancel`, { method: 'POST', headers: { 'X-Command-Id': commandId } })
  }

  /** 通用动作入口（ADR-0004 §5）：内核给出的 action id 原样回传，一次 POST 执行；返回本任务最新卡片与 followup 新建的任务。 */
  runTaskAction(taskId: string, actionId: string, commandId: string, text?: string): Promise<TaskActionResultDto> {
    return this.req<TaskActionResultDto>(`/user/tasks/${encodeURIComponent(taskId)}/actions/${encodeURIComponent(actionId)}`, {
      method: 'POST',
      ...(actionId.startsWith('followup:dig-deeper:') ? { mode: 'same-origin', redirect: 'error' } as const : {}),
      body: JSON.stringify({ command_id: commandId, ...(text ? { text } : {}) }),
    })
  }

  setTaskPriority(taskId: string, priority: number, commandId: string): Promise<WorkItemDto> {
    return this.req<WorkItemDto>(`/user/tasks/${encodeURIComponent(taskId)}/priority`, {
      method: 'POST',
      headers: { 'X-Command-Id': commandId },
      body: JSON.stringify({ priority }),
    })
  }

  setPaused(paused: boolean, commandId: string): Promise<SettingsDto> {
    return this.req<SettingsDto>('/user/settings', {
      method: 'PUT',
      headers: { 'X-Command-Id': commandId },
      body: JSON.stringify({ paused }),
    })
  }

  saveUiSetting(key: string, value: unknown): Promise<SettingsDto> {
    return this.req<SettingsDto>('/user/settings', {
      method: 'PUT',
      body: JSON.stringify({ ui_schema: { [key]: value } }),
    })
  }

  taskEquipment(id: string, choice?: { key: string; op: string }, signal?: AbortSignal) {
    return this.req<{ key: string; name: string; op: string }[]>(`/user/tasks/${encodeURIComponent(id)}/equipment`,
      choice ? { method: 'PUT', body: JSON.stringify(choice), signal } : { signal })
  }

  registeredPlugins(signal?: AbortSignal) {
    return this.req<PluginCatalogDto[]>('/user/plugins', { signal, cache: 'no-store' })
  }

  // Owner-only staging never follows a redirect or posts a local file to a
  // cross-origin API override. It does not use or modify the shared snapshot.
  importedWorkflows(signal?: AbortSignal) {
    return this.req<ImportedWorkflow[]>('/user/plugins/imports', {
      signal, mode: 'same-origin', redirect: 'error', cache: 'no-store',
    })
  }

  previewWorkflow(manifest: string, signal?: AbortSignal) {
    return this.req<ImportedWorkflow>('/user/plugins/preview', {
      method: 'POST', body: JSON.stringify({ manifest }), signal,
      mode: 'same-origin', redirect: 'error', cache: 'no-store',
    })
  }

  importWorkflow(manifest: string, sha256: string, signal?: AbortSignal) {
    return this.req<ImportedWorkflow>('/user/plugins/import', {
      method: 'POST', body: JSON.stringify({ manifest, sha256, confirm: true }), signal,
      mode: 'same-origin', redirect: 'error', cache: 'no-store',
    })
  }

  /** Only the owner-only, create-only draft endpoints accept imported material.
   * Never retry these writes through the legacy shared UPSERT route. */
  private toolbox(path: string, body: unknown, signal: AbortSignal) {
    return this.req<unknown>('/user/capabilities/drafts' + path, {
      method: body === undefined ? 'GET' : 'POST', body: JSON.stringify(body),
      signal, mode: 'same-origin', redirect: 'error', cache: 'no-store',
    })
  }
  privateDrafts(signal: AbortSignal) {
    return this.toolbox('', undefined, signal)
  }
  previewDraft(source: ToolboxSource, signal: AbortSignal) {
    return this.toolbox('/preview', source, signal)
  }
  createDraft(source: ToolboxSource, sha256: string, signal: AbortSignal) {
    return this.toolbox('', { ...source, sha256, confirm: true }, signal)
  }
  publishSkill(slug: string, sha256: string, signal: AbortSignal) {
    return this.toolbox('/publish', { slug, sha256, confirm: true }, signal)
  }

  capabilities(catalog = false, signal?: AbortSignal) {
    return this.req<CapabilityView[]>('/user/capabilities' + (catalog ? '?catalog_only=true' : ''), { signal })
  }

  writeCapability(kind: Kind, slug: string, change: CapabilityWrite) {
    return this.req(`/user/capabilities/${kind}/${encodeURIComponent(slug)}`, {
      method: change.method, headers: { 'X-Command-Id': uid('cmd') }, body: JSON.stringify(change.body),
    })
  }

  savePreference(key: string, value: string | null): Promise<Record<string, string>> {
    return this.req('/user/preferences', { method: 'PUT', body: JSON.stringify({ [key]: value }) })
  }

  toggleWorker(id: string, paused: boolean): Promise<unknown> {
    return this.req(`/user/workers/${id}/${paused ? 'pause' : 'resume'}`, { method: 'POST' })
  }

  /** 工具类档案（不是机器清单）；PUT 需要 X-Command-Id 做幂等。 */
  fetchExecutorProfiles(): Promise<ExecutorProfilesDto> {
    return this.req<ExecutorProfilesDto>('/user/executor-profiles')
  }

  putExecutorProfile(executorClass: string, profile: ExecutorProfileRequest, commandId: string): Promise<ExecutorProfileDto> {
    return this.req<ExecutorProfileDto>(`/user/executor-profiles/${encodeURIComponent(executorClass)}`, {
      method: 'PUT',
      headers: { 'X-Command-Id': commandId },
      body: JSON.stringify(profile),
    })
  }

  /** 在明确选中的控制服务主机上绑定和启动只读 Worker。 */
  localExecutorSetup(classes: readonly string[], commandId: string, alsoEnrollWorker = true): Promise<LocalSetupResultDto> {
    return this.req<LocalSetupResultDto>('/user/executor-local-setup', {
      method: 'POST',
      headers: { 'X-Command-Id': commandId },
      body: JSON.stringify({ target: 'control-host', classes: [...classes], also_enroll_worker: alsoEnrollWorker }),
    })
  }

  createJoinCode(classes: readonly string[], note = ''): Promise<JoinCodeCreatedDto> {
    return this.req<JoinCodeCreatedDto>('/user/join-codes', {
      method: 'POST',
      body: JSON.stringify({ classes: [...classes], note }),
    })
  }

  listJoinCodes(): Promise<readonly JoinCodeViewDto[]> {
    return this.req<JoinCodeViewDto[]>('/user/join-codes')
  }

  revokeJoinCode(codeId: string): Promise<JoinCodeRevokeDto> {
    return this.req<JoinCodeRevokeDto>(`/user/join-codes/${encodeURIComponent(codeId)}`, { method: 'DELETE' })
  }

  /**
   * Opens the SSE stream. `onerror` alone is not enough: a proxy that keeps the downstream
   * response open after the upstream dies never fires it, so a watchdog treats "no event for
   * STREAM_STALE_MS" as a disconnect (the kernel heartbeats every 15s).
   */
  openStream(handlers: StreamHandlers, after = 0, staleMs: number = STREAM_STALE_MS): () => void {
    this.workLookupActivity.clear()
    const start = Math.max(0, after)
    const es = new EventSource(`${this.base}/user/stream?after=${start}${this.epoch ? `&epoch=${encodeURIComponent(this.epoch)}` : ''}&work_activity=true`)
    let last = start
    let settled = false
    let watchdog: ReturnType<typeof setTimeout> | null = null
    const cursor = (event: Event) => {
      const value = Math.max(0, Number((event as MessageEvent).lastEventId) || 0)
      last = value
      handlers.onCursor?.(value)
      return value
    }
    const settle = (reason: StreamDisconnect['reason']) => {
      if (settled) return
      settled = true
      if (watchdog !== null) clearTimeout(watchdog)
      es.close()
      this.workLookupActivity.clear()
      handlers.onDisconnect({ reason, status: null, cursor: last })
    }
    const arm = () => {
      if (watchdog !== null) clearTimeout(watchdog)
      watchdog = setTimeout(() => settle('stale'), staleMs)
    }
    const on = (name: string, handler: (event: MessageEvent) => void) => {
      es.addEventListener(name, (event) => {
        if (settled) return
        arm()
        const frame = JSON.parse((event as MessageEvent).data)
        if (frame.epoch) this.epoch = frame.epoch
        handler(event as MessageEvent)
      })
    }
    // Activity never becomes a message, reasoning row, or next replay cursor.
    es.addEventListener('turn_activity', (event) => {
      if (settled) return
      try {
        if (this.workLookupActivity.receive(JSON.parse((event as MessageEvent).data))) arm()
      } catch { /* An invalid transient frame does not affect normal replay. */ }
    })
    on('message', (e) => handlers.onMessage({ ...JSON.parse(e.data), cursor: cursor(e) }))
    on('task', (e) => {
      const payload = JSON.parse(e.data)
      if (payload.task) handlers.onWorkItem({ ...payload.task, cursor: cursor(e) })
    })
    on('gate', (e) => handlers.onGate({ ...JSON.parse(e.data), cursor: cursor(e) }))
    on('turn', (e) => {
      const frame = JSON.parse(e.data)
      if (frame.session_id === 'user:primary' && frame.channel === 'web') {
        if (frame.phase === 'start') this.workLookupActivity.dismiss(frame.turn_id)
        if (frame.phase === 'end') this.workLookupActivity.finish(frame.turn_id)
      }
      handlers.onTurn({ ...frame, cursor: cursor(e) })
    })
    on('runtime', (e) => handlers.onRuntime({ ...JSON.parse(e.data), cursor: cursor(e) }))
    on('resync_required', (e) => { cursor(e); settle('resync') })
    on('heartbeat', (e) => { cursor(e); handlers.onHeartbeat() })
    // Never rely on the browser's silent retry: close, report the last cursor, let the caller re-snapshot and re-subscribe.
    es.onerror = () => settle('stream')
    arm()
    return () => {
      settled = true
      if (watchdog !== null) clearTimeout(watchdog)
      es.close()
      this.workLookupActivity.clear()
    }
  }
}
