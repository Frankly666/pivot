import { isCloud, isIntranetHttp, isRestrictedCloud } from './cloud'
import { visit } from 'jsonc-parser'
import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex } from '@noble/hashes/utils.js'
import type { CapabilityView, CapabilityWrite, Kind, Tier } from '../contracts/capabilities'
import type {
  MarketplaceInstallReq, MarketplaceInstallResult, MarketplaceKind, MarketplacePublishReq, MarketplacePublishResult,
  MarketplaceSnapshot, MarketplaceSource, MarketplaceUnpublishResult, MarketplaceUpdatePolicy, McpLiveServer,
} from '../contracts/marketplace'
import type { PluginCatalogDto } from '../contracts/api'
import type { ToolboxDraft, ToolboxSource } from '../contracts/toolbox'
import type { ImportedWorkflow } from '../contracts/workflow'
import { requestUuid, uid } from './ids'
import type { AutoConfigureResultDto, OrchestrationRoutingDto } from '../contracts/orchestration'
import type { AttachmentDto, LocalSetupResultDto, ConsoleDto, DecisionChoice, ExecutorProfileDto, ExecutorProfileRequest, ExecutorProfilesDto, JoinCodeCreatedDto, MessageDto, MessageReceiptDto, MessageSubmissionDto, SettingsDto, SnapshotDto, TaskDetailDto, TerminalSessionDto, WalkerDto, WorkerNodeDto, WorkItemDto } from '../contracts/api'
import type { WorkerTemplateDeleteResult, WorkerTemplateDto, WorkerTemplatePatch, WorkerTemplateWrite } from '../contracts/workerTemplates'
import { STREAM_STALE_MS } from './reconnect'
import { TurnLookupActivityState } from './turnLookupActivity'
import { TurnStatusState } from './turnStatus'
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
import type { Thread, ThreadMetaPatch, Question, AgentProbe, ConfigProposalBlock, DailyLiveStatus } from '../contracts/daily'

export interface NavigationOrder {
  revision: number
  order: string[]
}

export type CloudCapabilityAction = 'rename' | 'enable' | 'disable' | 'delete'

export interface CloudCapability {
  kind: Kind
  slug: string
  name: string
  summary: string
  status: string
  enabled: boolean
  auto_attach: boolean
  installed?: boolean
  access_tier: Tier
  source: string
  version: string
  allowed_actions: CloudCapabilityAction[]
  executable: boolean
}

export interface CloudCapabilities {
  catalog: CloudCapability[]
  workspace: CloudCapability[]
  can_manage: boolean
  can_draft: boolean
}

export interface CloudCapabilityReceipt {
  state: 'managed' | 'deleted'
  kind: Kind
  slug: string
  version: string
  capability: CloudCapability | null
}

type UnknownRecord = Record<string, unknown>
const CLOUD_DRAFT_NAME = /^[a-z][a-z0-9-]{1,39}$/
const SHA256_HEX = /^[a-f0-9]{64}$/
const PREVIEW_TICKET = /^[A-Za-z0-9_-]{32}$/
const UUID_V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/
const CLOUD_ACTIONS = new Set<CloudCapabilityAction>(['rename', 'enable', 'disable', 'delete'])
const CLOUD_SOURCES = new Set(['builtin', 'user', 'intranet-http', 'unknown'])
const CLOUD_MCP_URL = /^https:\/\/((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24})(?:\/(?:[a-z0-9_-]{1,24}\/){0,4}[a-z0-9_-]{0,24})?$/
const CLOUD_LOCAL_HOST = /\.(?:localhost|local|localdomain|internal|intranet|home|corp|lan|private|test|invalid|onion|arpa|nip\.io|sslip\.io)$/

function asRecord(value: unknown): UnknownRecord | null {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as UnknownRecord : null
}

function cloudHeaders(commandId: string) {
  return { 'X-Pivot-Intent': 'cloud', 'X-Command-Id': commandId }
}

const sameOrigin = { mode: 'same-origin', cache: 'no-store', redirect: 'error' } as const
export const CLOUD_SETUP_BASE = '/pivot2/api/v1/user/cloud/'

export function requestOwnerAccess(fields?: Record<string, string>) {
  return fetch('/pivot2/access', {
    ...sameOrigin, method: fields ? 'POST' : 'GET',
    headers: { 'Content-Type': 'application/json', 'X-Pivot-Intent': 'access' },
    body: fields && JSON.stringify(fields),
  })
}

export function requestCloudSetup(path: 'setup' | 'pair-worker' | 'verify', data?: object) {
  return fetch(CLOUD_SETUP_BASE + path, {
    ...sameOrigin, credentials: 'same-origin', method: data ? 'POST' : 'GET',
    headers: { 'Content-Type': 'application/json', ...cloudHeaders(requestUuid()) },
    body: data && JSON.stringify(data),
  })
}

export async function cloudStatus<T>(resource: 'status' | 'executor-status', signal?: AbortSignal): Promise<T> {
  const result = await fetch(CLOUD_SETUP_BASE + resource, { ...sameOrigin, credentials: 'same-origin', signal })
  if (!result.ok) throw new Error()
  return result.json()
}

export function requestRelease(signal?: AbortSignal, action?: 'check' | 'confirm' | 'cancel', args?: object) {
  const path = action ? '/user/cloud/release/' + action : '/user/release-status'
  const url = new URL(resolveApiBase() + path, window.location.href)
  if (url.origin !== window.location.origin) return
  return fetch(url, {
    method: action ? 'POST' : 'GET', signal, cache: 'no-store', mode: 'same-origin', credentials: 'same-origin',
    headers: action ? { 'Content-Type': 'application/json', 'X-Pivot-Intent': 'cloud' } : undefined,
    body: action ? JSON.stringify(args ?? {}) : undefined,
  })
}

function parseSkillMeta(content: string) {
  const lines = content.trim().split(/\r?\n/)
  const meta: { name?: string; description?: string; title?: string } = {}
  let body = lines
  if (lines[0]?.trim() === '---') {
    const end = lines.indexOf('---', 1)
    if (end > 0) {
      for (const line of lines.slice(1, end)) {
        const match = /^(name|description):[ \t]*([^!&*|>{}\[\]#\s].{0,199})$/.exec(line)
        if (match && meta[match[1] as 'name' | 'description'] === undefined) {
          meta[match[1] as 'name' | 'description'] = match[2]!.trim().replace(/^['"]+|['"]+$/g, '')
        }
      }
      body = lines.slice(end + 1)
    }
  }
  const title = body.find(line => line.trim())?.trim().replace(/^#+/, '').trim()
  if (title) meta.title = title
  return meta
}

function cloudSlug(value: string) {
  const slug = value.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')
    .slice(0, 40).replace(/-+$/g, '')
  return CLOUD_DRAFT_NAME.test(slug) ? slug : ''
}

function checkUniqueJson(text: string) {
  const seen: Set<string>[] = []
  visit(text, {
    onObjectBegin() { seen.push(new Set()) },
    onObjectEnd() { seen.pop() },
    onObjectProperty(key) {
      const keys = seen[seen.length - 1]
      if (!keys || keys.has(key)) throw new Error('MCP JSON 无效。')
      keys.add(key)
    },
  })
}

export function cloudSha256(text: string): string {
  return bytesToHex(sha256(new TextEncoder().encode(text)))
}

function cloudSkillName(source: ToolboxSource) {
  if (source.slug) {
    if (!CLOUD_DRAFT_NAME.test(source.slug)) throw new Error('私有草稿标识需为 2–40 位小写字母、数字或短横线。')
    return source.slug
  }
  const meta = parseSkillMeta(source.content)
  for (const candidate of [source.name, meta.name, meta.title]) {
    if (!candidate) continue
    const slug = cloudSlug(candidate)
    if (slug) return slug
  }
  return 'skill-' + cloudSha256(source.content).slice(0, 12)
}

function cloudMcp(source: ToolboxSource) {
  let root: UnknownRecord | null
  try {
    checkUniqueJson(source.content)
    root = asRecord(JSON.parse(source.content))
  } catch { throw new Error('MCP JSON 无效。') }
  const servers = asRecord(root?.mcpServers)
  const entries = servers ? Object.entries(servers) : []
  if (!root || Object.keys(root).length !== 1 || entries.length !== 1) throw new Error('仅支持一个 HTTPS MCP。')
  const [slug, raw] = entries[0]!
  const server = asRecord(raw)
  if (!server || !CLOUD_DRAFT_NAME.test(slug) || Object.keys(server).some(key => key !== 'url' && key !== 'type')
      || (server.type !== undefined && server.type !== 'http') || typeof server.url !== 'string') {
    throw new Error('MCP JSON 无效。')
  }
  const match = CLOUD_MCP_URL.exec(server.url)
  if (!match || match[1]!.length > 253 || CLOUD_LOCAL_HOST.test(match[1]!)) {
    throw new Error('仅支持一个公开 HTTPS MCP。')
  }
  return { slug, url: server.url }
}

async function cloudSourcePayload(source: ToolboxSource) {
  if (!source.content.trim()) throw new Error('请选择文件或填写内容。')
  if (new TextEncoder().encode(source.content).length > 16 * 1024) throw new Error('每份草稿最多 16 KiB。')
  if (source.kind === 'skill') {
    const name = cloudSkillName(source)
    return { name, payload: { kind: 'skill', name, spec: { content: source.content } } }
  }
  const mcp = cloudMcp(source)
  return { name: mcp.slug, payload: { kind: 'mcp', name: mcp.slug, spec: { url: mcp.url } } }
}

function cloudRowForSource(source: ToolboxSource, name: string, sha256: string): ToolboxDraft {
  if (source.kind === 'skill') {
    const meta = parseSkillMeta(source.content)
    return { kind: 'skill', content: source.content, name, slug: name,
      summary: meta.description || '只读 Skill', sha256 }
  }
  return { kind: 'mcp', content: source.content, name, slug: name,
    summary: 'HTTPS MCP · 仅保存声明，不连接', sha256 }
}

function cloudDraftFromWire(raw: unknown): ToolboxDraft | null {
  const item = asRecord(raw)
  if (!item || (item.kind !== 'skill' && item.kind !== 'mcp')) return null
  const name = item.name
  const sha256 = item.sha256
  const spec = asRecord(item.spec)
  if (typeof name !== 'string' || !name || typeof sha256 !== 'string' || !SHA256_HEX.test(sha256) || !spec) return null
  if (item.kind === 'skill') {
    if (typeof spec.content !== 'string') return null
    const meta = parseSkillMeta(spec.content)
    return { kind: 'skill', content: spec.content, name, slug: name,
      summary: meta.description || '只读 Skill', sha256 }
  }
  if (typeof spec.url !== 'string') return null
  const server: UnknownRecord = { url: spec.url }
  if (spec.type === 'http') server.type = 'http'
  return { kind: 'mcp', content: JSON.stringify({ mcpServers: { [name]: server } }), name, slug: name,
    summary: 'HTTPS MCP · 仅保存声明，不连接', sha256 }
}

function parseCloudPreview(raw: unknown, source: ToolboxSource, serverName: string) {
  const item = asRecord(raw)
  const draft = asRecord(item?.draft)
  const spec = asRecord(draft?.spec)
  if (!item || item.state !== 'preview' || typeof item.id !== 'string' || !PREVIEW_TICKET.test(item.id)
      || typeof item.sha256 !== 'string' || !SHA256_HEX.test(item.sha256)
      || !draft || !spec || draft.kind !== source.kind || draft.name !== serverName
      || draft.enabled !== false || draft.auto_attach !== false || draft.access_tier !== 'readonly') {
    throw new Error('预览回执无效，未保存。')
  }
  if (source.kind === 'skill') {
    if (typeof spec.content !== 'string' || spec.content !== source.content) throw new Error('预览回执无效，未保存。')
  } else {
    const mcp = cloudMcp(source)
    if (typeof spec.url !== 'string' || spec.url !== mcp.url) throw new Error('预览回执无效，未保存。')
  }
  return { id: item.id, sha256: item.sha256, row: cloudRowForSource(source, serverName, item.sha256) }
}

function parseCloudCapability(raw: unknown, catalog: boolean): CloudCapability {
  const item = asRecord(raw)
  if (!item || !['skill', 'mcp', 'tool'].includes(String(item.kind))
      || typeof item.slug !== 'string' || !item.slug || typeof item.name !== 'string' || !item.name
      || typeof item.summary !== 'string'
      || typeof item.status !== 'string' || typeof item.enabled !== 'boolean' || typeof item.auto_attach !== 'boolean'
      || !['readonly', 'worktree', 'external'].includes(String(item.access_tier))
      || typeof item.source !== 'string' || !CLOUD_SOURCES.has(item.source) || typeof item.version !== 'string'
      || !Array.isArray(item.allowed_actions) || item.allowed_actions.some(value => typeof value !== 'string')
      || typeof item.executable !== 'boolean'
      || (catalog && typeof item.installed !== 'boolean')) {
    throw new Error('能力目录响应无效。')
  }
  const allowed = item.allowed_actions.filter((value): value is CloudCapabilityAction =>
    typeof value === 'string' && CLOUD_ACTIONS.has(value as CloudCapabilityAction))
  return {
    kind: item.kind as Kind, slug: item.slug, name: item.name, summary: item.summary, status: item.status,
    enabled: item.enabled, auto_attach: item.auto_attach,
    ...(catalog ? { installed: item.installed as boolean } : {}),
    access_tier: item.access_tier as Tier, source: item.source, version: item.version,
    allowed_actions: allowed, executable: item.executable,
  }
}

function parseCloudCapabilities(raw: unknown): CloudCapabilities {
  const data = asRecord(raw)
  if (!data || !Array.isArray(data.catalog) || !Array.isArray(data.workspace)
      || typeof data.can_manage !== 'boolean' || typeof data.can_draft !== 'boolean') {
    throw new Error('能力目录响应无效。')
  }
  return {
    catalog: data.catalog.map(item => parseCloudCapability(item, true)),
    workspace: data.workspace.map(item => parseCloudCapability(item, false)),
    can_manage: data.can_manage,
    can_draft: data.can_draft,
  }
}

function cloudView(item: CloudCapability): CapabilityView {
  return {
    kind: item.kind, slug: item.slug, name: item.name, summary: item.summary,
    category: item.source === 'builtin' ? 'builtin' : '', access_tier: item.access_tier,
    executors: [], requires: [], enabled: item.enabled, auto_attach: item.auto_attach,
    worker_env: {}, missing_env_keys: [], env_keys: [], executable: item.executable,
    ...(item.installed !== undefined ? { installed: item.installed } : {}),
    sha256: item.version, source: item.source,
  }
}

function parseManageReceipt(raw: unknown, action: CloudCapabilityAction,
  item: Pick<CloudCapability, 'kind' | 'slug' | 'version'>): CloudCapabilityReceipt {
  const data = asRecord(raw)
  const expected = action === 'delete' ? 'deleted' : 'managed'
  if (!data || data.state !== expected || data.kind !== item.kind || data.slug !== item.slug
      || typeof data.version !== 'string' || !/^[1-9][0-9]{0,8}$/.test(data.version)) {
    throw new Error('管理回执无效，请重新读取工作区。')
  }
  if (action === 'delete') {
    return { state: 'deleted', kind: item.kind, slug: item.slug, version: data.version, capability: null }
  }
  const capability = parseCloudCapability(data.capability, false)
  if (capability.kind !== item.kind || capability.slug !== item.slug || capability.version !== data.version
      || capability.source !== 'intranet-http' || capability.access_tier !== 'readonly'
      || capability.auto_attach !== false) {
    throw new Error('管理回执无效，请重新读取工作区。')
  }
  return { state: 'managed', kind: item.kind, slug: item.slug, version: data.version, capability }
}

export class KernelTransport {
  readonly workLookupActivity = new TurnLookupActivityState()
  readonly turnStatus = new TurnStatusState()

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

  probeAgents(signal?: AbortSignal, includeAcp = false) {
    return this.req<Record<string,AgentProbe>>('/user/executor-detection' + (includeAcp ? '?include_acp=true' : ''), { signal })
  }

  threads(signal?: AbortSignal) {
    return this.req<Thread[]>('/user/daily', { signal })
  }

  updateDailyThread(id: string, patch: ThreadMetaPatch) {
    return this.req<Thread>('/user/daily/' + encodeURIComponent(id), {
      method: 'PUT',
      body: JSON.stringify(patch),
    })
  }

  deleteDailyThread(id: string) {
    return this.req<{ id: string; deleted: boolean }>('/user/daily/' + encodeURIComponent(id), {
      method: 'DELETE',
    })
  }

  conversation(id: string, signal?: AbortSignal) {
    return this.req<MessageDto[]>('/user/daily/' + encodeURIComponent(id), { signal })
  }

  ask(id: string, body: Question) {
    if (isRestrictedCloud()) {
      const { mode: _ignored, model: _model, ...cloudBody } = body
      return this.req<MessageDto>('/user/cloud/daily/send', {
        method: 'POST', mode: 'same-origin', redirect: 'error', headers: { 'X-Pivot-Intent': 'cloud' },
        body: JSON.stringify({ ...cloudBody, thread: id }),
      })
    }
    const { mode, ...withoutMode } = body
    const payload = mode && mode !== 'chat' ? body : withoutMode
    return this.req<MessageDto>('/user/daily/' + encodeURIComponent(id), { method: 'POST', body: JSON.stringify(payload) })
  }

  applyDailyProposal(id: string, proposalId: string) {
    return this.req<ConfigProposalBlock>('/user/daily/' + encodeURIComponent(id) + '/proposals/' + encodeURIComponent(proposalId) + '/apply', { method: 'POST', body: '{}' })
  }

  dismissDailyProposal(id: string, proposalId: string) {
    return this.req<ConfigProposalBlock>('/user/daily/' + encodeURIComponent(id) + '/proposals/' + encodeURIComponent(proposalId) + '/dismiss', { method: 'POST', body: '{}' })
  }

  reconcileDailyProposal(id: string, proposalId: string, outcome: 'confirmed_applied' | 'confirmed_not_applied', note = '') {
    return this.req<ConfigProposalBlock>(
      '/user/daily/' + encodeURIComponent(id) + '/proposals/' + encodeURIComponent(proposalId) + '/reconcile',
      { method: 'POST', body: JSON.stringify({ outcome, note }) },
    )
  }

  stopDaily(id: string, turn: string) {
    if (isRestrictedCloud()) {
      return this.req('/user/cloud/daily/stop', {
        method: 'POST', mode: 'same-origin', redirect: 'error', headers: { 'X-Pivot-Intent': 'cloud' },
        body: JSON.stringify({ thread: id, turn_id: turn }),
      })
    }
    return this.req('/user/daily/' + encodeURIComponent(id) + '/stop?turn_id=' + encodeURIComponent(turn), { method: 'POST', body: '{}' })
  }

  followDaily(
    id: string,
    refresh: () => void,
    delta: (turn: string, text: string) => void,
    offline: () => void,
    status?: (payload: DailyLiveStatus) => void,
  ) {
    const source = new EventSource(this.base + '/user/daily/' + encodeURIComponent(id) + '/stream')
    source.onopen = refresh
    source.onerror = offline
    for (const name of ['turn','message','resync_required']) source.addEventListener(name,refresh)
    source.addEventListener('daily_text', event => {
      const data = JSON.parse((event as MessageEvent).data)
      delta(data.turn_id,data.text)
    })
    if (status) {
      source.addEventListener('daily_status', event => {
        try {
          const data = JSON.parse((event as MessageEvent).data) as DailyLiveStatus
          if (data && typeof data.turn_id === 'string' && typeof data.label === 'string') status(data)
        } catch {
          // Ignore malformed transient status frames so SSE stays alive.
        }
      })
    }
    return () => source.close()
  }

  private epoch?: string
  private cloudPreview?: {
    source: ToolboxSource
    serverName: string
    commandId: string
    ticket: string
    sha256: string
    row: ToolboxDraft
  }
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
    if (thread && isRestrictedCloud()) {
      return this.req<AttachmentDto>('/user/cloud/daily/attachments', {
        method: 'POST', body: file, signal, mode: 'same-origin', redirect: 'error',
        headers: {
          'Content-Type': 'application/octet-stream', 'X-Attachment-Name': encodeURIComponent(name),
          'X-Daily-Thread': thread, 'X-Pivot-Intent': 'cloud',
        },
      })
    }
    return this.req(thread ? '/user/daily/' + encodeURIComponent(thread) + '/attachments' : '/user/attachments', { method: 'POST', body: file, signal, headers: { 'Content-Type': 'application/octet-stream', 'X-Attachment-Name': encodeURIComponent(name) } })
  }

  attachmentPreview(handle: string, dailyThreadId?: string): string {
    const query = dailyThreadId ? `?thread=${encodeURIComponent(dailyThreadId)}` : ''
    return `${this.base}/user/attachments/${encodeURIComponent(handle)}${query}`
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

  fetchHostPlugins(signal?: AbortSignal) {
    return this.req<{
      readonly plugins: readonly { readonly name: string; readonly requires: readonly string[]; readonly provides: readonly string[] }[]
      readonly extensions?: readonly {
        readonly id: string; readonly name: string; readonly version: string; readonly description: string
        readonly enabled: boolean; readonly has_backend: boolean; readonly has_frontend: boolean
        readonly config_schema?: readonly { readonly key: string; readonly type: 'string' | 'int' | 'float' | 'bool'; readonly label: string; readonly default: unknown; readonly description?: string }[]
        readonly config?: Readonly<Record<string, unknown>>
      }[]
      readonly diagnostics?: readonly { readonly name: string; readonly status: string; readonly error: string; readonly source: string }[]
      readonly services: readonly string[]
      readonly events: readonly string[]
      readonly waterfalls: readonly string[]
    }>('/user/host/plugins', {
      signal, mode: 'same-origin', redirect: 'error', cache: 'no-store',
    })
  }

  toggleHostExtension(extId: string, enabled: boolean) {
    return this.req<{ readonly id: string; readonly enabled: boolean; readonly mounted: boolean }>(
      '/user/host/extensions/' + encodeURIComponent(extId) + '/toggle',
      { method: 'POST', mode: 'same-origin', redirect: 'error', body: JSON.stringify({ enabled }) },
    )
  }

  reloadHostExtension(extId: string) {
    return this.req<{ readonly id: string; readonly reloaded: boolean; readonly enabled: boolean; readonly mounted: boolean }>(
      '/user/host/extensions/' + encodeURIComponent(extId) + '/reload',
      { method: 'POST', mode: 'same-origin', redirect: 'error' },
    )
  }

  updateHostExtensionConfig(extId: string, config: Record<string, unknown>) {
    return this.req<{ readonly id: string; readonly config: Record<string, unknown> }>(
      '/user/host/extensions/' + encodeURIComponent(extId) + '/config',
      { method: 'PUT', mode: 'same-origin', redirect: 'error', body: JSON.stringify(config) },
    )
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
  private cloudDraft(action: 'preview' | 'confirm' | 'list' | 'publish-skill', body: unknown,
    commandId: string, signal: AbortSignal) {
    return this.req<unknown>('/user/capability-drafts/' + action, {
      method: 'POST', body: JSON.stringify(body), signal, mode: 'same-origin', redirect: 'error', cache: 'no-store',
      headers: cloudHeaders(commandId),
    })
  }
  async privateDrafts(signal: AbortSignal): Promise<unknown> {
    if (!isCloud()) return this.toolbox('', undefined, signal)
    if (!isIntranetHttp() || this.base !== '/pivot2/api/v1') throw new Error('私有草稿仅支持受保护的内网主人工作台。')
    const data = asRecord(await this.cloudDraft('list', {}, requestUuid(), signal))
    if (!data || !Array.isArray(data.drafts)) throw new Error('私有草稿响应无效。')
    const rows: unknown[] = []
    for (const raw of data.drafts) {
      const item = asRecord(raw)
      if (!item) { rows.push(null); continue }
      if (item.kind !== 'skill' && item.kind !== 'mcp') continue
      const converted = cloudDraftFromWire(item)
      rows.push(converted ?? null)
    }
    return rows
  }
  async previewDraft(source: ToolboxSource, signal: AbortSignal) {
    if (!isCloud()) return this.toolbox('/preview', source, signal)
    if (!isIntranetHttp() || this.base !== '/pivot2/api/v1') throw new Error('私有草稿仅支持受保护的内网主人工作台。')
    const { name, payload } = await cloudSourcePayload(source)
    const commandId = requestUuid()
    const preview = parseCloudPreview(await this.cloudDraft('preview', payload, commandId, signal), source, name)
    this.cloudPreview = { source, serverName: name, commandId, ticket: preview.id, sha256: preview.sha256,
      row: preview.row }
    return preview.row
  }
  async createDraft(source: ToolboxSource, sha256: string, signal: AbortSignal) {
    if (!isCloud()) return this.toolbox('', { ...source, sha256, confirm: true }, signal)
    if (!isIntranetHttp() || this.base !== '/pivot2/api/v1') throw new Error('私有草稿仅支持受保护的内网主人工作台。')
    const pending = this.cloudPreview
    if (!pending || pending.source.kind !== source.kind || pending.source.content !== source.content
        || pending.source.name !== source.name || pending.source.slug !== source.slug
        || pending.sha256 !== sha256) {
      throw new Error('预览已失效，请重新预览。')
    }
    this.cloudPreview = undefined
    const result = asRecord(await this.cloudDraft('confirm',
      { id: pending.ticket, sha256: pending.sha256 }, pending.commandId, signal))
    if (!result || result.state !== 'private' || result.sha256 !== pending.sha256 || result.enabled !== false) {
      throw new Error('保存回执无效，请重新核对私有草稿。')
    }
    return pending.row
  }
  async publishSkill(slug: string, sha256: string, signal: AbortSignal) {
    if (!isCloud()) return this.toolbox('/publish', { slug, sha256, confirm: true }, signal)
    if (!isIntranetHttp() || this.base !== '/pivot2/api/v1') throw new Error('私有草稿仅支持受保护的内网主人工作台。')
    if (!CLOUD_DRAFT_NAME.test(slug) || !SHA256_HEX.test(sha256)) throw new Error('草稿标识或摘要无效。')
    const commandId = requestUuid()
    const listing = asRecord(await this.cloudDraft('list', {}, commandId, signal))
    if (!listing || !Array.isArray(listing.drafts) || typeof listing.id !== 'string'
        || !PREVIEW_TICKET.test(listing.id)) {
      throw new Error('请重新核对私有草稿后再加入工作区。')
    }
    const matches = listing.drafts.filter(item => {
      const row = asRecord(item)
      return row?.kind === 'skill' && row.name === slug
    })
    const selected = matches.length === 1 ? asRecord(matches[0]) : null
    if (!selected || selected.sha256 !== sha256) throw new Error('草稿已变化，请重新核对私有草稿。')
    const raw = await this.cloudDraft('publish-skill',
      { name: slug, sha256, confirm: true, id: listing.id }, commandId, signal)
    const receipt = asRecord(raw)
    if (!receipt || receipt.state !== 'workspace' || receipt.sha256 !== sha256
        || typeof receipt.content_sha256 !== 'string' || !SHA256_HEX.test(receipt.content_sha256)
        || receipt.kind !== 'skill' || receipt.slug !== slug || typeof receipt.name !== 'string'
        || receipt.enabled !== false || receipt.auto_attach !== false
        || receipt.access_tier !== 'readonly' || receipt.executable !== false
        || receipt.source !== 'intranet-http') {
      throw new Error('加入工作区回执无效，请重新核对。')
    }
    return {
      state: 'workspace' as const, kind: 'skill' as const, slug: receipt.slug, name: receipt.name,
      enabled: false, auto_attach: false, access_tier: 'readonly', executable: false,
      sha256: receipt.content_sha256,
    }
  }

  async cloudCapabilities(signal?: AbortSignal): Promise<CloudCapabilities> {
    if (!isCloud() || this.base !== '/pivot2/api/v1') throw new Error('仅云端同源工作台提供此视图。')
    return parseCloudCapabilities(await this.req<unknown>('/user/cloud/capabilities', {
      signal, mode: 'same-origin', redirect: 'error', cache: 'no-store',
    }))
  }

  async capabilities(catalog = false, signal?: AbortSignal): Promise<CapabilityView[]> {
    if (isRestrictedCloud()) {
      const snapshot = await this.cloudCapabilities(signal)
      return (catalog ? snapshot.catalog : snapshot.workspace).map(cloudView)
    }
    return this.req<CapabilityView[]>('/user/capabilities' + (catalog ? '?catalog_only=true' : ''), { signal })
  }

  writeCapability(kind: Kind, slug: string, change: CapabilityWrite) {
    if (isRestrictedCloud()) return Promise.reject(new Error('云端工作区只支持明确的改名、启停或删除。'))
    return this.req(`/user/capabilities/${kind}/${encodeURIComponent(slug)}`, {
      method: change.method, headers: { 'X-Command-Id': uid('cmd') }, body: JSON.stringify(change.body),
    })
  }

  workerTemplates(enabledOnly = false, signal?: AbortSignal): Promise<WorkerTemplateDto[]> {
    const query = enabledOnly ? '?enabled_only=true' : ''
    return this.req<WorkerTemplateDto[]>(`/user/worker-templates${query}`, { signal })
  }

  saveWorkerTemplate(slug: string, body: WorkerTemplateWrite): Promise<WorkerTemplateDto> {
    if (isRestrictedCloud()) return Promise.reject(new Error('云端工作区暂不支持修改 Worker 模板。'))
    return this.req<WorkerTemplateDto>(`/user/worker-templates/${encodeURIComponent(slug)}`, {
      method: 'PUT', headers: { 'X-Command-Id': requestUuid() }, body: JSON.stringify(body),
    })
  }

  patchWorkerTemplate(slug: string, body: WorkerTemplatePatch): Promise<WorkerTemplateDto> {
    if (isRestrictedCloud()) return Promise.reject(new Error('云端工作区暂不支持修改 Worker 模板。'))
    return this.req<WorkerTemplateDto>(`/user/worker-templates/${encodeURIComponent(slug)}`, {
      method: 'PATCH', headers: { 'X-Command-Id': requestUuid() }, body: JSON.stringify(body),
    })
  }

  resetWorkerTemplate(slug: string): Promise<WorkerTemplateDto> {
    if (isRestrictedCloud()) return Promise.reject(new Error('云端工作区暂不支持重置 Worker 模板。'))
    return this.req<WorkerTemplateDto>(`/user/worker-templates/${encodeURIComponent(slug)}/reset`, {
      method: 'POST', headers: { 'X-Command-Id': requestUuid() }, body: JSON.stringify({}),
    })
  }

  deleteWorkerTemplate(slug: string): Promise<WorkerTemplateDeleteResult> {
    if (isRestrictedCloud()) return Promise.reject(new Error('云端工作区暂不支持删除 Worker 模板。'))
    return this.req<WorkerTemplateDeleteResult>(`/user/worker-templates/${encodeURIComponent(slug)}`, {
      method: 'DELETE', headers: { 'X-Command-Id': requestUuid() },
    })
  }

  async manageCapability(
    item: Pick<CloudCapability, 'kind' | 'slug' | 'version'>,
    action: CloudCapabilityAction,
    name?: string,
    signal?: AbortSignal,
    commandId = requestUuid(),
  ): Promise<CloudCapabilityReceipt> {
    if (!isCloud() || !isIntranetHttp() || this.base !== '/pivot2/api/v1') {
      throw new Error('仅受保护的内网主人工作台可以管理能力。')
    }
    if (!CLOUD_ACTIONS.has(action) || item.kind !== 'skill' || !CLOUD_DRAFT_NAME.test(item.slug)
        || !/^[1-9][0-9]{0,8}$/.test(item.version) || !UUID_V4.test(commandId)) {
      throw new Error('管理请求无效。')
    }
    const body: Record<string, unknown> = {
      action, kind: item.kind, slug: item.slug, version: item.version,
    }
    if (action === 'rename') {
      const value = typeof name === 'string' ? name.trim() : ''
      if (!value || value.length > 60) throw new Error('请填写不超过 60 个字符的显示名称。')
      body.name = value
    }
    if (action === 'delete') body.confirm = true
    const raw = await this.req<unknown>('/user/cloud/capabilities/manage', {
      method: 'POST', signal, mode: 'same-origin', redirect: 'error', cache: 'no-store',
      headers: cloudHeaders(commandId), body: JSON.stringify(body),
    })
    return parseManageReceipt(raw, action, item)
  }

  savePreference(key: string, value: string | null): Promise<Record<string, string>> {
    return this.req('/user/preferences', { method: 'PUT', body: JSON.stringify({ [key]: value }) })
  }

  toggleWorker(id: string, paused: boolean): Promise<unknown> {
    return this.req(`/user/workers/${id}/${paused ? 'pause' : 'resume'}`, {
      method: 'POST',
      body: JSON.stringify({}),
    })
  }

  /** 工具类档案（不是机器清单）；PUT 需要 X-Command-Id 做幂等。 */
  fetchExecutorProfiles(includeAcp = false): Promise<ExecutorProfilesDto> {
    return this.req<ExecutorProfilesDto>(includeAcp ? '/user/executor-profiles?include_acp=1' : '/user/executor-profiles')
  }

  putExecutorProfile(executorClass: string, profile: ExecutorProfileRequest, commandId: string): Promise<ExecutorProfileDto> {
    return this.req<ExecutorProfileDto>(`/user/executor-profiles/${encodeURIComponent(executorClass)}`, {
      method: 'PUT',
      headers: { 'X-Command-Id': commandId },
      body: JSON.stringify(profile),
    })
  }

  autoConfigureExecutors(body?: { include_worktree?: boolean; prefer_flash_main?: boolean }): Promise<AutoConfigureResultDto> {
    return this.req<AutoConfigureResultDto>('/user/executors/auto-configure', {
      method: 'POST',
      body: JSON.stringify(body ?? {}),
    })
  }

  fetchExecutorRouting(): Promise<OrchestrationRoutingDto> {
    return this.req<OrchestrationRoutingDto>('/user/executors/routing')
  }

  putExecutorRouting(body: { default_executor: string | null; priority?: readonly string[] }): Promise<OrchestrationRoutingDto> {
    return this.req<OrchestrationRoutingDto>('/user/executors/routing', {
      method: 'PUT',
      body: JSON.stringify(body),
    })
  }

  /** 在明确选中的控制服务主机上绑定和启动只读 Worker。 */
  localExecutorSetup(classes: readonly string[], commandId: string, alsoEnrollWorker = true, installIfMissing = false): Promise<LocalSetupResultDto> {
    return this.req<LocalSetupResultDto>('/user/executor-local-setup', {
      method: 'POST',
      headers: { 'X-Command-Id': commandId },
      body: JSON.stringify({
        target: 'control-host',
        classes: [...classes],
        also_enroll_worker: alsoEnrollWorker,
        ...(installIfMissing ? { install_if_missing: true } : {}),
      }),
    })
  }

  createJoinCode(classes: readonly string[], note = ''): Promise<JoinCodeCreatedDto> {
    return this.req<JoinCodeCreatedDto>('/user/join-codes', {
      method: 'POST',
      body: JSON.stringify({ classes: [...classes], note }),
    })
  }

  listJoinCodes(): Promise<readonly { code_id: string; created_at: string; expires_at: string; remaining: number; note: string; classes: string[] }[]> {
    return this.req('/user/join-codes')
  }

  fetchMarketplace(forceRefresh = false, signal?: AbortSignal): Promise<MarketplaceSnapshot> {
    return this.req<MarketplaceSnapshot>(`/user/marketplace${forceRefresh ? '?force_refresh=true' : ''}`, { signal, cache: 'no-store' })
  }

  installMarketplaceItem(req: MarketplaceInstallReq): Promise<MarketplaceInstallResult> {
    return this.req<MarketplaceInstallResult>('/user/marketplace/install', { method: 'POST', body: JSON.stringify(req) })
  }

  addMarketplaceSource(req: { name: string; kind: 'http' | 'local_dir'; location: string; publish_token?: string }): Promise<MarketplaceSource> {
    return this.req('/user/marketplace/sources', { method: 'POST', body: JSON.stringify(req), redirect: 'error' })
  }

  setMarketplaceSourceToken(sourceId: string, publish_token: string): Promise<{ id: string; can_publish: boolean }> {
    return this.req(`/user/marketplace/sources/${encodeURIComponent(sourceId)}/token`, {
      method: 'PUT', body: JSON.stringify({ publish_token }), redirect: 'error',
    })
  }

  publishToMarketplace(req: MarketplacePublishReq): Promise<MarketplacePublishResult> {
    return this.req('/user/marketplace/publish', { method: 'POST', body: JSON.stringify(req), redirect: 'error' })
  }

  unpublishFromMarketplace(sourceId: string, kind: MarketplaceKind, slug: string): Promise<MarketplaceUnpublishResult> {
    return this.req(`/user/marketplace/published/${encodeURIComponent(sourceId)}/${kind}/${encodeURIComponent(slug)}`, { method: 'DELETE' })
  }

  removeMarketplaceSource(sourceId: string): Promise<{ id: string; deleted: boolean }> {
    return this.req<{ id: string; deleted: boolean }>(`/user/marketplace/sources/${encodeURIComponent(sourceId)}`, { method: 'DELETE' })
  }

  removeMarketplacePlugin(slug: string): Promise<{ slug: string; deleted: boolean }> {
    return this.req<{ slug: string; deleted: boolean }>(`/user/marketplace/plugins/${encodeURIComponent(slug)}`, { method: 'DELETE' })
  }

  setMarketplacePolicy(update_policy: MarketplaceUpdatePolicy): Promise<{ update_policy: MarketplaceUpdatePolicy }> {
    return this.req<{ update_policy: MarketplaceUpdatePolicy }>('/user/marketplace/policy', { method: 'PUT', body: JSON.stringify({ update_policy }) })
  }

  fetchLiveMcpTools(forceRefresh = false, signal?: AbortSignal): Promise<readonly McpLiveServer[]> {
    return this.req('/user/mcp/tools' + (forceRefresh ? '?force_refresh=true' : ''), { signal, cache: 'no-store' })
  }

  revokeJoinCode(codeId: string): Promise<{ code_id: string; revoked: boolean }> {
    return this.req(`/user/join-codes/${encodeURIComponent(codeId)}`, { method: 'DELETE' })
  }

  /**
   * Opens the SSE stream. `onerror` alone is not enough: a proxy that keeps the downstream
   * response open after the upstream dies never fires it, so a watchdog treats "no event for
   * STREAM_STALE_MS" as a disconnect (the kernel heartbeats every 15s).
   */
  openStream(handlers: StreamHandlers, after = 0, staleMs: number = STREAM_STALE_MS): () => void {
    this.workLookupActivity.clear()
    this.turnStatus.clear()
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
      this.turnStatus.clear()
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
    es.addEventListener('turn_status', (event) => {
      if (settled) return
      try {
        if (this.turnStatus.receive(JSON.parse((event as MessageEvent).data))) arm()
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
      if (frame.phase === 'end') this.turnStatus.finish(frame.turn_id)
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
      this.turnStatus.clear()
    }
  }
}
