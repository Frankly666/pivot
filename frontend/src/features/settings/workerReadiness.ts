import type { ExecutorProfileDto, WorkerNodeDto } from '../../contracts/api'
import type { AgentProbe } from '../../contracts/daily'

/* jobs.available_executors uses a 90 second window. An enrollment also sets
 * last_seen_at, so a recent timestamp alone is never evidence of an adapter. */
export const BUNDLED_TOOL = 'claude-code'
export const LOCAL_TOOLS = new Set(['claude-code', 'codex', 'pi', 'cursor'])
export const isLocalTool = (id: string) => LOCAL_TOOLS.has(id)

export function reportsAdapter(worker: WorkerNodeDto | undefined, id: string) {
  const version = worker?.labels?.[`executor:${id}`]
  if (version === true || (typeof version === 'number' && version > 0)) return true
  return typeof version === 'string' && !/^(?:|0|false|off|none|null|unavailable|unknown|disabled|missing)$/i.test(version.trim())
}

export function nodeIssue(worker: WorkerNodeDto | undefined, now: number) {
  if (!worker) return '未找到这个节点，请重新选择。'
  if (worker.revoked) return '节点已撤销，请重新接入。'
  if (worker.paused) return '节点已暂停，请在下方恢复。'
  const elapsed = now - Date.parse(worker.last_seen_at ?? '')
  if (!Number.isFinite(elapsed) || elapsed < 0 || elapsed > 90_000) return '未收到最近 90 秒的有效上报。'
  if (worker.labels?.coordinator_v1 !== true) return '尚未上报调度能力。'
  return null
}

/** The browser's platform (and a one-time enrollment) are not measurements of the worker. */
export function workerSystem(worker: WorkerNodeDto | undefined, now: number) {
  if (nodeIssue(worker, now)) return null
  const os = worker?.labels?.os
  if (typeof os !== 'string') return null
  switch (os.trim().toLowerCase()) {
    case 'linux': return 'Linux'
    case 'darwin':
    case 'macos':
    case 'mac': return 'macOS'
    default: return null
  }
}

export function localToolAvailable(id: string, probe?: AgentProbe) {
  return isLocalTool(id) && probe?.adapter === true && probe.installed === true
}

export function checkWorker({
  id, profile, probe, modelIds, target, worker, now, loading, failure, paused,
}: {
  id: string; profile?: ExecutorProfileDto; probe?: AgentProbe
  modelIds: readonly string[]; target: string; worker?: WorkerNodeDto
  now: number; loading: boolean; failure: boolean; paused: boolean
}) {
  const tool = !profile ? '缺少执行器档案。' : !profile.enabled ? '档案已停用，请先在下方启用。'
    : target ? (reportsAdapter(worker, id) ? null : '目标节点没有上报该工具的适配器。')
      : !isLocalTool(id) || probe?.adapter === false ? '还没有内置适配器。'
        : probe?.installed === false ? '控制面未找到命令，请先按官方指南安装。'
          : localToolAvailable(id, probe) ? null : '无法确认控制面上的安装情况。'
  const model = !modelIds.length ? '请在上方刷新模型目录，必要时先到 Magpie 授权。'
    : !profile || !modelIds.includes(profile.model) ? '档案模型不在已验证的目录中。' : null
  const node = paused ? '工作台调度已暂停。'
    : profile && !profile.allowed_access.includes('readonly') ? '当前档案不允许只读任务。'
    : !target ? '完成配置并启动工作机后，选择已登记的节点复查。'
    : nodeIssue(worker?.id === target ? worker : undefined, now)
  const state = failure ? 'failed' : loading ? 'checking' : tool || model || node ? 'missing' : 'ready'
  return { state, tool, model, node } as const
}
