import { useState } from 'react'
import { Check, RefreshCw } from 'lucide-react'
import type { ExecutorProfilesDto } from '../../contracts/api'
import type { SetupRoute } from './AgentSetup'
import type { useAgentDetection } from './AgentDetection'
import { AppearanceSelect } from './appearanceControls'
import { CATALOG_LABELS, EXECUTOR_CATALOG } from './executorCatalog'
import { BUNDLED_TOOL, checkWorker, reportsAdapter, workerSystem } from './workerReadiness'
import './worker-guide.css'

const labels = {
  checking: '检查中', failed: '验证失败', missing: '缺少连接步骤', ready: '基础检查通过 · 未验证接单',
}

export function WorkerGuide({
  detection, profiles, modelIds, paused, loading, failure, onConfigure,
}: {
  detection: ReturnType<typeof useAgentDetection>
  profiles: ExecutorProfilesDto | null
  modelIds: readonly string[]
  paused: boolean
  loading: boolean
  failure: boolean
  onConfigure: (id: string, route?: SetupRoute) => void
}) {
  const { picker, target, node, local, now, check } = detection
  const [choice, setChoice] = useState('')
  const tools = EXECUTOR_CATALOG.filter(({ id, group }) => group === 'worker'
    && profiles?.known_classes.includes(id) && profiles.profiles[id]
    && (id === BUNDLED_TOOL || (target && reportsAdapter(node, id))))
  const entries = tools.map(({ id, label }) => ({ value: id, label }))
  const tool = entries.find(({ value }) => value === choice)
    ?? entries.find(({ value }) => target && reportsAdapter(node, value)
      && profiles?.profiles[value]?.enabled && modelIds.includes(profiles.profiles[value].model))
    ?? entries.find(({ value }) => target && reportsAdapter(node, value))
    ?? entries[0]
  const id = tool?.value ?? BUNDLED_TOOL
  const profile = tool ? profiles?.profiles[id] : undefined
  const report = checkWorker({ id, profile, modelIds, probe: local?.[id], target, worker: node,
    now, paused, loading: loading || detection.loading, failure: failure || detection.error })
  const pending = report.state === 'checking'
  const failed = report.state === 'failed'
  const system = target && !pending && !failed ? workerSystem(node, now) : null
  const steps = [
    { key: 'tool', name: '工具', issue: report.tool, ok: target
      ? String(node?.labels[`executor:${id}`]).startsWith('toml-') ? '上报了自定义适配器，未核实命令' : '目标节点已上报适配器'
      : '检测到命令与内置适配器' },
    { key: 'model', name: 'Magpie', issue: report.model, ok: '模型已在目录中，尚未验证真实调用' },
    { key: 'node', name: '调度', issue: report.node, ok: node?.labels.readonly_only ? '最近 90 秒有上报 · 仅只读' : '最近 90 秒有调度上报' },
  ]
  const needsModel = !modelIds.length
  const canConnect = !target && id === BUNDLED_TOOL && profile?.enabled && !report.model
  const canLocal = canConnect && !report.tool && local?.[id]?.managed_setup === true
  const more = EXECUTOR_CATALOG.filter(({ id }) => !entries.some(e => e.value === id))
  return (
    <section className="worker-guide" tabIndex={-1} data-worker-guide="" data-guide-state={report.state} aria-label="接入工作机">
      <header>
        <h2>接入工作机</h2>
        <button type="button" data-worker-check="" onClick={check} disabled={pending || loading || failure}>
          <RefreshCw size={14} aria-hidden="true" />
          {pending ? '检查中…' : failed ? '重新检查' : '一键检查'}
        </button>
      </header>
      <p>只检查配置和节点上报，不安装软件、不派发任务。</p>
      <div className="worker-guide__fields">
        <label>目标机器{picker}</label>
        <label>执行工具
          {entries.length > 1
            ? <AppearanceSelect ariaLabel="执行工具" value={id} options={entries} onChange={setChoice} />
            : <output aria-label="执行工具">{tool?.label ?? (loading ? '正在读取…' : '暂无可用工具')}</output>}
        </label>
      </div>
      <div role="status" className="worker-guide__result" aria-atomic="true">
        <strong>{report.state === 'ready' && !system ? '系统未核验' : labels[report.state]}</strong>
        {!failed && !pending && <p data-worker-system="">
          {!target ? '工作机启动后会自动识别 macOS 或 Linux。'
            : system ? `节点上报：${system}。能否接单取决于任务要求。` : '暂无有效的系统上报。'}
        </p>}
        {failed ? <p>{failure ? '连接中断或档案读取失败，请恢复连接并重新读取档案。' : '无法获取检测结果，请检查连接后重试。'}</p>
          : !pending && <ol>
            {steps.map(({ key, name, issue, ok }, i) => (
              <li key={key} data-guide-step={key}>
                <span aria-hidden="true">{issue ? i + 1 : <Check size={14} />}</span>
                <b>{name}</b><span>{issue ?? ok}</span>
              </li>
            ))}
          </ol>}
      </div>
      {!pending && !failed && <div className="worker-guide__actions">
        {needsModel && <button type="button" onClick={() => {
          document.querySelector<HTMLButtonElement>('.brain-card [aria-label="刷新模型目录"]')?.focus()
        }}>前往模型目录</button>}
        {canLocal && <button type="button" data-guide-connect="local"
          onClick={() => onConfigure(id, 'local')}>连接本机</button>}
        {tool && !canLocal && <button type="button" onClick={() => onConfigure(id)}>
          {!target && local?.[id]?.installed === false ? '查看安装指引' : '查看配置'}
        </button>}
        {canConnect && <button type="button" data-guide-connect="remote"
          onClick={() => onConfigure(id, 'remote')}>接入远程节点</button>}
        <small>{target ? '只核对上报与控制面目录，未验证授权、推理或接单。' : '控制服务所在机器可能不是当前设备；一键配置仅在受信本机主人工作台可用。'}</small>
      </div>}
      {more.length > 0 && <details>
        <summary>其他工具与支持情况</summary>
        <p>当前只有 {CATALOG_LABELS[BUNDLED_TOOL]} 内置执行适配器。已登记节点可按实际上报的能力检查。</p>
        <ul>{more.map(({ id, label, group }) => <li key={id}>
          <span>{label}</span>
          <span>{group === 'worker' && profiles?.known_classes.includes(id) ? '仅预设 · 待适配' : '尚未接入'}</span>
        </li>)}</ul>
      </details>}
    </section>
  )
}
