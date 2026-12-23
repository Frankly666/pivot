import { AppearanceSelect } from './appearanceControls'
import { useEffect, useEffectEvent, useState } from 'react'
import { ExternalLink } from 'lucide-react'
import type { AgentProbe } from '../../contracts/daily'
import type { WorkerNodeDto } from '../../contracts/api'
import type { ConsoleDispatch } from '../../registry/types'
import type { KernelTransport } from '../../lib/transport'
import { BUNDLED_TOOL, isLocalTool, nodeIssue, reportsAdapter } from './workerReadiness'
import { CATALOG_LABELS, GUIDES } from './executorCatalog'

type WorkerObservation = { id: string; since: number; classId?: string }
export type Recheck = (worker?: WorkerObservation) => void
export type Detection = {
  status: string; adapter: boolean; remote: boolean; installed?: boolean | null
  managedSetup?: boolean; managedOnline?: boolean
}

// Local setup can reuse an existing identity. Its last report may predate this process.
function managedIssue(node: WorkerNodeDto | undefined, since: number, now: number, classId = BUNDLED_TOOL) {
  if (node?.paused || node?.revoked) return nodeIssue(node, now)
  const seen = Date.parse(node?.last_seen_at ?? '')
  if (!node || !(seen > since) || now - seen >= 90_000) return '等待本次配置后的新心跳。'
  return nodeIssue(node, now) || (node.labels.readonly_only !== true ? '未上报只读模式。'
    : reportsAdapter(node, classId) ? null : `未上报 ${CATALOG_LABELS[classId] ?? classId} 适配器。`)
}

export function useAgentDetection(api: KernelTransport, refresh: number, connected: boolean,
  workers: readonly WorkerNodeDto[], observeWorkers?: ConsoleDispatch['observeWorkers']) {
  const [target, select] = useState('')
  const [revision, setRevision] = useState(0)
  const [now, setNow] = useState(Date.now)
  const [local, setLocal] = useState<Record<string, AgentProbe>>()
  const [error, fail] = useState(false)
  const [nodes, receive] = useState<{
    source: readonly WorkerNodeDto[]; fresh: readonly WorkerNodeDto[]
  }>()
  const [loading, setLoading] = useState(true)
  const [observation, track] = useState<WorkerObservation>()
  const check: Recheck = worker => {
    if (worker?.id && Number.isFinite(worker.since)) {
      track(worker)
      select(worker.id)
    }
    setRevision(n => n + 1)
  }
  const watching = observation?.id === target ? observation : undefined
  const snapshot = useEffectEvent(() => workers)
  const share = useEffectEvent((fresh: readonly WorkerNodeDto[]) => observeWorkers?.(fresh))

  useEffect(() => {
    const tick = setInterval(() => setNow(Date.now()), 5_000)
    return () => clearInterval(tick)
  }, [])
  useEffect(() => {
    setLoading(connected)
    fail(false)
    setLocal(undefined)
    receive(undefined)
    if (!connected) return
    const abort = new AbortController()
    let next: ReturnType<typeof setTimeout> | undefined
    let deadline: ReturnType<typeof setTimeout> | undefined
    let tries = 0
    // Keep the guide and setup row on one read-only snapshot. Never refetch
    // (and seed) executor profiles while waiting for the managed heartbeat.
    const read = async () => {
      // A shell refresh between retries supersedes earlier reads only.
      const source = snapshot()
      deadline = setTimeout(() => {
        abort.abort()
        fail(true)
        setLoading(false)
      }, 8_000)
      try {
        const [probes, reported] = await Promise.all([
          target ? undefined : api.probeAgents(abort.signal),
          target || revision ? api.fetchWorkers(abort.signal) : undefined,
        ])
        if (abort.signal.aborted) return
        const time = Date.now()
        setNow(time)
        setLocal(probes)
        receive(reported ? { source, fresh: reported } : undefined)
        fail(false)
        const current = snapshot()
        const node = (source === current ? reported : current)?.find(w => w.id === target)
        if (!watching || node?.paused || node?.revoked || !managedIssue(node, watching.since, time, watching.classId)) {
          // Publish once, without a second fetch. A shell refresh wins over an older read.
          if (source === current && reported) share(reported)
          return
        }
      } catch {
        if (!abort.signal.aborted) fail(true)
      } finally {
        clearTimeout(deadline)
        if (!abort.signal.aborted) setLoading(false)
      }
      if (watching && !abort.signal.aborted && tries < 5) {
        next = setTimeout(read, tries === 0 ? 750 : 1_500)
        tries++
      }
    }
    void read()
    return () => { abort.abort(); clearTimeout(deadline); clearTimeout(next) }
  }, [api, refresh, connected, target, revision, watching])

  // A newer snapshot (including pause/revoke) supersedes a previous read.
  const available = nodes?.source === workers ? nodes.fresh : workers
  const node = available.find(w => w.id === target)
  const issue = (worker: WorkerNodeDto) => worker.id === observation?.id
    ? managedIssue(worker, observation.since, now, observation.classId) : nodeIssue(worker, now)
  const waiting = watching && managedIssue(node, watching.since, now, watching.classId)
  const detect = (id: string): Detection => {
    const remote = Boolean(target)
    const reported = reportsAdapter(node, id)
    const adapter = connected && !error && !loading && (remote ? reported : isLocalTool(id) && local?.[id]?.adapter === true)
    const installed = local?.[id]?.installed
    const status = !connected ? '连接中断' : error ? '检测失败' : loading ? '检测中…' : remote
      ? waiting || nodeIssue(node, now) || (reported ? '适配器已上报' : '未上报此能力')
      : installed == null ? '未知' : installed ? '已安装' : '未检测到'
    return { status, adapter, remote, installed, managedSetup: !remote && local?.[id]?.managed_setup === true,
      managedOnline: Boolean(watching && (!watching.classId || watching.classId === id) && connected && !error && !loading && !waiting) }
  }
  const picker = <AppearanceSelect ariaLabel="目标设备" value={target} onChange={select} minMenuWidth={240}
    placeholder={target ? '设备已失效，请重新选择' : '当前本机'}
    options={[
      { value: '', label: '当前本机' },
      ...available.map(w => ({ value: w.id, label: w.name || w.id })),
    ]}
  />
  return { picker, detect, target, node, local, now, loading, error, check, issue, waiting, available }
}

export function AgentGuide({ id, detection }: { id: string; detection: Detection }) {
  const guide = GUIDES[id]
  if (!guide) return null
  return <section className="agent-guide p2-agent-guide" aria-label="安装与接入说明">
    <a href={guide.url} target="_blank" rel="noopener noreferrer">
      <ExternalLink size={16} aria-hidden="true" />
      官方安装指南
    </a>
    <ol>
      <li>在{detection.remote ? '目标节点' : '本机'}安装后，运行 <code>{guide.command} --version</code>。找不到命令时检查服务的 PATH，再重新检测。</li>
      <li>在目标机完成 Magpie 授权并检查模型可用性。请勿在此粘贴密钥。</li>
      <li>{!detection.adapter
        ? '未检测到对应 Worker 适配器。可保存预设，实际执行需要在目标节点安装并启用适配器。'
        : isLocalTool(id) ? '保存配置后，可直接点击「一键接入」，或通过下方入口配置本机 / 远程节点。'
          : '该节点已上报适配器。这里只能保存档案，不会安装或登记节点。'}</li>
      <li>确认节点在线后，从工作页派发只读测试，在流程线核对实际节点和回执。未领取时检查权限、能力标签和心跳。</li>
    </ol>
  </section>
}
