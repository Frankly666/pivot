import { EXECUTOR_CATALOG, WORKER_CLASSES } from './executorCatalog'
import { cloudStatus } from '../../lib/transport'

export type CloudStatus = {
  catalog_state: 'empty' | 'verified' | 'unverified' | 'timeout' | 'unavailable'
  models: string[]
  selected: string | null
  verified_at: string | null
  worker: 'unavailable'
}

export type ExecutorState = 'unconfigured' | 'partial' | 'online'
export type ExecutorReason = 'no_registration' | 'pending_report' | 'stale' | 'paused' | 'missing_adapter' | 'revoked'
export type ExecutorNodeCounts = {
  readonly total: number
  readonly online: number
  readonly pending_report: number
  readonly stale: number
  readonly paused: number
  readonly revoked: number
  readonly unclassified: number
}
export type ExecutorStatusEntry = {
  readonly id: string
  readonly state: ExecutorState
  readonly reason: ExecutorReason | null
  readonly online_nodes: number
  readonly last_report_at: string | null
}
export type ExecutorStatus = {
  readonly checked_at: string
  readonly valid_until: string
  readonly state: ExecutorState
  readonly last_report_at: string | null
  readonly nodes: ExecutorNodeCounts
  readonly executors: readonly ExecutorStatusEntry[]
}

export const EXECUTOR_STATES: readonly ExecutorState[] = ['unconfigured', 'partial', 'online']
export const EXECUTOR_REASONS: readonly ExecutorReason[] = [
  'no_registration', 'pending_report', 'stale', 'paused', 'missing_adapter', 'revoked',
]
export const NODE_COUNT_KEYS = [
  'total', 'online', 'pending_report', 'stale', 'paused', 'revoked', 'unclassified',
] as const
export const WORKER_PRESETS = EXECUTOR_CATALOG.filter(entry => WORKER_CLASSES.includes(entry.id))
export const FUTURE_PRESETS = EXECUTOR_CATALOG.filter(entry => entry.group === 'magpie-soon')
export const EXECUTOR_STATE_LABEL: Record<ExecutorState, string> = {
  unconfigured: '未配置',
  partial: '部分配置',
  online: '已在线',
}
export const EXECUTOR_STATE_DETAIL: Record<ExecutorState, string> = {
  unconfigured: '尚未看到节点登记记录。请按下方官方预设与服务器终端准备步骤检查。',
  partial: '已有节点登记，但尚未满足在线条件：可能待上报、上报已过期、已暂停、已撤销，或缺少对应适配器。',
  online: '最近 90 秒内有未撤销、未暂停的节点上报调度能力，并报告了对应适配器；不代表授权、推理或接单成功。',
}
export const REASON_DETAIL: Record<ExecutorReason, string> = {
  no_registration: '尚未看到节点登记记录，这不代表服务器没有安装该 CLI。',
  pending_report: '节点已登记，尚未收到有效的调度上报。',
  stale: '最近一次有效上报已超过 90 秒，当前不计为在线。',
  paused: '对应节点已暂停，恢复并重新上报后才可能在线。',
  missing_adapter: '节点有最近的调度上报，但没有报告该工具类适配器。',
  revoked: '对应节点已撤销，不再计为在线。',
}
const probeFallback = '未收到指定模型的完整兼容回复，请检查 Magpie 配置。'
const probeMessages = new Map<string, string>([
  ['timeout', '所选模型在 30 秒内未完成验证。请稍后重试，或检查 Magpie 线路的响应速度。'],
  ['gateway_unavailable', 'Magpie 网关暂时不可用，未能完成验证。请检查 Magpie 连接后重试。'],
  ['upstream_rejected', '上游供应商拒绝了验证请求。请检查供应商凭据和额度，以及该模型是否可用。'],
  ['not_event_stream', '所选模型未返回标准流式文本响应。请检查 Magpie 线路的兼容性后重试。'],
  ['too_large', '所选模型的验证响应超出限制。请检查 Magpie 线路配置后重试。'],
  ['invalid_stream', '所选模型返回的流式响应格式无效。请检查模型兼容性后重试。'],
  ['model_mismatch', '上游返回的模型与所选线路不一致。请检查 Magpie 线路映射。'],
  ['unsupported_content', '所选模型返回了非普通文本内容，无法完成验证。请检查模型兼容性后重试。'],
  ['incomplete_answer', '所选模型未返回完整文本答案。请检查模型兼容性后重试。'],
  ['answer_mismatch', '所选模型未按要求原样返回测试 JSON。请检查模型兼容性后重试。'],
])

export function probeFailureMessage(detail: unknown): string {
  return typeof detail === 'string' ? probeMessages.get(detail) ?? probeFallback : probeFallback
}

export async function readProbeFailure(response: Response): Promise<string> {
  try {
    const payload: unknown = await response.json()
    if (payload !== null && typeof payload === 'object' && 'detail' in payload) {
      return probeFailureMessage((payload as { detail?: unknown }).detail)
    }
  } catch {
    return probeFallback
  }
  return probeFallback
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isDateString(value: unknown): value is string {
  return typeof value === 'string' && Number.isFinite(Date.parse(value))
}

function isCount(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
}

const EXECUTOR_ID_RE = /^[a-z][a-z0-9-]{1,39}$/

export function parseExecutorStatus(value: unknown): ExecutorStatus | undefined {
  if (!isRecord(value) || !isDateString(value.checked_at) || !isDateString(value.valid_until)) return undefined
  if (typeof value.state !== 'string' || !EXECUTOR_STATES.includes(value.state as ExecutorState)) return undefined
  const overallState = value.state as ExecutorState
  const extensible = typeof value.schema_version === 'number' && Number.isSafeInteger(value.schema_version) && value.schema_version >= 2
  let lastReportAt: string | null
  if (value.last_report_at === null) lastReportAt = null
  else if (isDateString(value.last_report_at)) lastReportAt = value.last_report_at
  else return undefined
  if (!isRecord(value.nodes) || !Array.isArray(value.executors)) return undefined
  if (extensible ? value.executors.length === 0 : value.executors.length !== WORKER_CLASSES.length) return undefined

  const nodes = {} as Record<(typeof NODE_COUNT_KEYS)[number], number>
  for (const key of NODE_COUNT_KEYS) {
    const count = value.nodes[key]
    if (!isCount(count)) return undefined
    nodes[key] = count
  }
  if (nodes.total !== nodes.online + nodes.pending_report + nodes.stale
      + nodes.paused + nodes.revoked + nodes.unclassified) return undefined

  const seen = new Set<string>()
  const executors: ExecutorStatusEntry[] = []
  for (const raw of value.executors) {
    if (!isRecord(raw) || typeof raw.id !== 'string' || seen.has(raw.id)) {
      return undefined
    }
    if (extensible ? !EXECUTOR_ID_RE.test(raw.id) : !WORKER_CLASSES.includes(raw.id)) {
      return undefined
    }
    const id = raw.id
    seen.add(id)
    if (typeof raw.state !== 'string' || !EXECUTOR_STATES.includes(raw.state as ExecutorState)) return undefined
    const state = raw.state as ExecutorState
    if (!isCount(raw.online_nodes)) return undefined
    if (raw.online_nodes > nodes.online) return undefined
    let entryLastReport: string | null
    if (raw.last_report_at === null) entryLastReport = null
    else if (isDateString(raw.last_report_at)) entryLastReport = raw.last_report_at
    else return undefined

    let reason: ExecutorReason | null
    if (state === 'online') {
      if (raw.reason !== null || raw.online_nodes < 1) return undefined
      reason = null
    } else if (state === 'unconfigured') {
      if (raw.reason !== 'no_registration' || raw.online_nodes !== 0) return undefined
      reason = 'no_registration'
    } else if (state === 'partial') {
      if (typeof raw.reason !== 'string' || raw.reason === 'no_registration'
          || !EXECUTOR_REASONS.includes(raw.reason as ExecutorReason) || raw.online_nodes !== 0) {
        return undefined
      }
      reason = raw.reason as ExecutorReason
    } else {
      return undefined
    }
    executors.push({
      id,
      state,
      reason,
      online_nodes: raw.online_nodes,
      last_report_at: entryLastReport,
    })
  }
  if (!extensible && seen.size !== WORKER_CLASSES.length) return undefined

  const derivedState: ExecutorState = nodes.total === 0 ? 'unconfigured'
    : executors.some(item => item.state === 'online') ? 'online' : 'partial'
  if (overallState !== derivedState) return undefined
  if ((nodes.online > 0) !== executors.some(item => item.state === 'online')) return undefined
  return {
    checked_at: value.checked_at,
    valid_until: value.valid_until,
    state: overallState,
    last_report_at: lastReportAt,
    nodes,
    executors,
  }
}

export function formatTime(value: string) {
  const date = new Date(value)
  return Number.isFinite(date.getTime())
    ? new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'medium', hour12: false }).format(date)
    : value
}

export function readStatus(signal?: AbortSignal) {
  return cloudStatus<CloudStatus>('status', signal)
}

export function readExecutorStatus(signal?: AbortSignal) {
  return cloudStatus('executor-status', signal)
}

export function directoryLabel(value: CloudStatus) {
  switch (value.catalog_state) {
    case 'unverified': return '尚未读取模型目录'
    case 'empty': return '目录为空，请先配置 Magpie'
    case 'timeout': return '读取目录超时，请稍后刷新'
    case 'unavailable': return '目录不可用，请检查 Magpie 连接'
    case 'verified': return value.models.length ? '已读取目录' : '目录里没有明确的供应商/模型 ID'
  }
}
