import { AppearanceSelect } from './appearanceControls'
import { useEffect, useState } from 'react'
import { ExternalLink } from 'lucide-react'
import type { AgentProbe } from '../../contracts/daily'
import type { WorkerNodeDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'
import { BUNDLED_TOOL, nodeIssue, reportsAdapter } from './workerReadiness'
import { GUIDES } from './executorCatalog'

export type Detection = { status: string; adapter: boolean; remote: boolean; installed?: boolean | null; managedSetup?: boolean }

export function useAgentDetection(api: KernelTransport, refresh: number, connected: boolean, workers: readonly WorkerNodeDto[]) {
  const [target, select] = useState('')
  const [revision, setRevision] = useState(0)
  const [now, setNow] = useState(Date.now)
  const [local, setLocal] = useState<Record<string, AgentProbe>>()
  const [error, fail] = useState(false)
  const [nodes, receive] = useState<{
    source: readonly WorkerNodeDto[]; fresh: readonly WorkerNodeDto[]
  }>()
  const [loading, setLoading] = useState(true)
  const check = () => setRevision(n => n + 1)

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
    const deadline = setTimeout(() => {
      abort.abort()
      fail(true)
      setLoading(false)
    }, 8_000)
    // The guide's read-only recheck must not refetch (and seed) executor profiles.
    void Promise.all([
      target ? undefined : api.probeAgents(abort.signal),
      target || revision ? api.fetchWorkers(abort.signal) : undefined,
    ]).then(([probes, reported]) => {
      if (abort.signal.aborted) return
      setNow(Date.now())
      setLocal(probes)
      receive(reported ? { source: workers, fresh: reported } : undefined)
    }).catch(() => {
      if (!abort.signal.aborted) fail(true)
    }).finally(() => {
      clearTimeout(deadline)
      if (!abort.signal.aborted) setLoading(false)
    })
    return () => { abort.abort(); clearTimeout(deadline) }
  }, [api, refresh, connected, target, revision])

  // A newer snapshot (including pause/revoke) supersedes a previous read.
  const available = nodes?.source === workers ? nodes.fresh : workers
  const node = available.find(w => w.id === target)
  const detect = (id: string): Detection => {
    const remote = Boolean(target)
    const reported = reportsAdapter(node, id)
    const adapter = connected && !error && !loading && (remote ? reported : id === BUNDLED_TOOL && local?.[id]?.adapter === true)
    const installed = local?.[id]?.installed
    const status = !connected ? '连接中断' : error ? '检测失败' : loading ? '检测中…' : remote
      ? nodeIssue(node, now) || (reported ? '适配器已上报' : '未上报此能力')
      : installed == null ? '未知' : installed ? '已安装' : '未检测到'
    return { status, adapter, remote, installed, managedSetup: !remote && local?.[id]?.managed_setup === true }
  }
  const picker = <AppearanceSelect ariaLabel="目标机器" value={target} onChange={select} minMenuWidth={240}
    placeholder={target ? '节点已失效，请重新选择' : '控制服务所在机器'}
    options={[
      { value: '', label: '控制服务所在机器' },
      ...available.map(w => ({ value: w.id, label: w.name || w.id })),
    ]}
  />
  return { picker, detect, target, node, local, now, loading, error, check, available }
}

export function AgentGuide({ id, detection }: { id: string; detection: Detection }) {
  const guide = GUIDES[id]
  if (!guide) return null
  return <section className="agent-guide">
    <a href={guide.url} target="_blank" rel="noopener noreferrer">官方安装指南 <ExternalLink size={13}/></a>
    <ol>
      <li>在{detection.remote ? '目标节点' : '本机'}安装后，运行 <code>{guide.command} --version</code>。找不到命令时检查服务的 PATH，再重新检测。</li>
      <li>在目标机完成 Magpie 授权并检查模型可用性。请勿在此粘贴密钥。</li>
      <li>{!detection.adapter
        ? '未检测到对应 Worker 适配器。可保存预设，实际执行需要在目标节点安装并启用适配器。'
        : id === BUNDLED_TOOL ? '保存配置后，通过下方入口接入节点。远程节点需在受信网络中按说明登记。'
          : '该节点已上报适配器。这里只能保存档案，不会安装或登记节点。'}</li>
      <li>确认节点在线后，从工作页派发只读测试，在流程线核对实际节点和回执。未领取时检查权限、能力标签和心跳。</li>
    </ol>
  </section>
}
