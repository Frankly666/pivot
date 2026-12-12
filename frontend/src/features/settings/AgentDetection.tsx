import { useEffect, useState } from 'react'
import { ExternalLink } from 'lucide-react'
import type { AgentProbe } from '../../contracts/daily'
import type { WorkerNodeDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'
import { activeWorkerCount } from '../../ui/ConsoleTopbar'
import { GUIDES } from './executorCatalog'

export type Detection = { status: string; adapter: boolean; remote: boolean }

export function useAgentDetection(api: KernelTransport, refresh: number, connected: boolean, workers: readonly WorkerNodeDto[]) {
  const [target,select] = useState('')
  const [local,set] = useState<Record<string, AgentProbe>>()
  const [error,fail] = useState(false)
  const [nodes,receive] = useState<readonly WorkerNodeDto[]>()
  useEffect(() => {
    const abort = new AbortController()
    fail(false); set(undefined); receive(undefined)
    if (connected) {
      const work = target ? api.fetchWorkers(abort.signal).then(receive) : api.probeAgents(abort.signal).then(set)
      void work.catch(() => { if (!abort.signal.aborted) fail(true) })
    }
    return () => abort.abort()
  },[api,refresh,connected,target])
  const node = (nodes ?? workers).find(w => w.id === target)
  const online = node && activeWorkerCount([node],Date.now()) > 0
  const detect = (id: string): Detection => {
    const remote = !!target
    const reported = Boolean(node?.labels['executor:'+id])
    const adapter = remote ? reported : !!local?.[id]?.adapter
    const status = !connected ? '连接中断' : error ? '检测失败' : remote
      ? !nodes ? '检测中…' : !node ? '节点未知' : node.paused ? '节点已暂停' : !online ? '节点离线'
        : reported ? '已登记 · 在线' : '未上报此能力'
      : !local ? '检测中…' : local[id]?.installed == null ? '未知' : local[id].installed ? '已安装' : '未检测到'
    return {status, adapter, remote}
  }
  const picker = <label className="agent-target">目标机器
    <select value={target} onChange={e => select(e.target.value)}>
      <option value="">本机（控制面）</option>
      {(nodes ?? workers).map(w => <option key={w.id} value={w.id}>{w.name || w.id}</option>)}
    </select>
    <small>{target ? '依据节点最近上报的执行器信息' : '检查服务进程可见的命令，不读取登录信息'}</small>
  </label>
  return { picker, detect }
}

export function AgentGuide({ id, detection }: { id: string; detection: Detection }) {
  const guide = GUIDES[id]
  if (!guide) return null
  return <section className="agent-guide">
    <a href={guide.url} target="_blank" rel="noopener noreferrer">官方安装指南 <ExternalLink size={13}/></a>
    <ol>
      <li>在{detection.remote ? '目标节点' : '本机'}安装后，运行 <code>{guide.command} --version</code>。找不到命令时检查服务的 PATH，再重新检测。</li>
      <li>在目标机完成 Magpie 授权并检查模型可用性。请勿在此粘贴密钥。</li>
      <li>{detection.adapter ? '保存配置后，通过下方入口接入节点。' :
        '未检测到对应 Worker 适配器。可保存预设，实际执行需要在目标节点安装并启用适配器。'}远程节点需在受信网络中按接入说明登记。</li>
      <li>确认节点在线后，从工作页派发只读测试，在流程线核对实际节点和回执。未领取时检查权限、能力标签和心跳。</li>
    </ol>
  </section>
}
