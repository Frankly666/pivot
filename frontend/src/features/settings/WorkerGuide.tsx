import { useEffect, useRef, useState } from 'react'
import { Check, MessageSquare, RefreshCw, ShieldAlert } from 'lucide-react'
import type { ExecutorProfilesDto } from '../../contracts/api'
import type { SetupRoute } from './AgentSetup'
import type { useAgentDetection } from './AgentDetection'
import { AppearanceSelect } from './appearanceControls'
import { EXECUTOR_CATALOG } from './executorCatalog'
import { BUNDLED_TOOL, checkWorker, isLocalTool, reportsAdapter, workerSystem } from './workerReadiness'
import './worker-guide.css'
import { pushStatusToast } from '../../ui/CraftToast'
import { useFullTurnSpin } from '../../ui/waitingMotion'

const labels = {
  checking: '检查中', failed: '验证失败', missing: '缺少连接步骤', ready: '已接入 Pivot',
}

export function WorkerGuide({
  detection, profiles, modelIds, paused, loading, failure, connected = true, onConfigure, onOpenDailyConfig,
}: {
  detection: ReturnType<typeof useAgentDetection>
  profiles: ExecutorProfilesDto | null
  modelIds: readonly string[]
  paused: boolean
  loading: boolean
  failure: boolean
  connected?: boolean
  onConfigure: (id: string, route?: SetupRoute) => void
  onOpenDailyConfig?: (seed?: string) => void
}) {
  const { picker, target, node, local, now, check } = detection
  const [choice, setChoice] = useState('')
  const tools = EXECUTOR_CATALOG.filter(({ id, group }) => group === 'worker'
    && profiles?.known_classes.includes(id) && profiles.profiles[id]
    && (isLocalTool(id) || (target && reportsAdapter(node, id))))
  const entries = tools.map(({ id, label }) => ({ value: id, label }))
  const tool = entries.find(({ value }) => value === choice)
    ?? entries.find(({ value }) => target && reportsAdapter(node, value)
      && profiles?.profiles[value]?.enabled && modelIds.includes(profiles.profiles[value].model))
    ?? entries.find(({ value }) => target && reportsAdapter(node, value))
    ?? entries[0]
  const id = tool?.value ?? BUNDLED_TOOL
  const profile = tool ? profiles?.profiles[id] : undefined
  const result = checkWorker({ id, profile, modelIds, probe: local?.[id], target, worker: node,
    now, paused, loading: loading || detection.loading, failure: failure || detection.error })
  const report = detection.waiting && (result.state === 'missing' || result.state === 'ready')
    ? { ...result, state: 'missing', node: detection.waiting } : result
  const pending = report.state === 'checking'
  const failed = report.state === 'failed'
  const onlineCount = connected && !failed
    ? detection.available.filter(worker => !detection.issue(worker)).length
    : 0
  const unselectedOnline = !target && onlineCount > 0 && !paused
    && (!profile || profile.allowed_access.includes('readonly'))
  const nodeIssueText = unselectedOnline
    ? `已连接 ${onlineCount} 台设备，在上方「目标设备」选择后可查看详情。`
    : report.node
  const system = target && !pending && !failed && !detection.waiting ? workerSystem(node, now) : null
  const steps = [
    { key: 'tool', name: '工具', issue: report.tool, ok: target
      ? String(node?.labels[`executor:${id}`]).startsWith('toml-') ? '上报了自定义适配器，未核实命令' : '目标节点已上报适配器'
      : '检测到命令与内置适配器' },
    { key: 'model', name: 'Magpie', issue: report.model, ok: '模型已在目录中，尚未验证真实调用' },
    { key: 'node', name: '调度', issue: nodeIssueText, ok: node?.labels.readonly_only ? '最近 90 秒有上报 · 仅只读' : '最近 90 秒有调度上报' },
  ]
  const needsInstall = !target && local?.[id]?.installed === false
  const needsModel = !modelIds.length || Boolean(report.model)
  const canConnect = !target && isLocalTool(id) && profile?.enabled && (id === 'cursor' || !report.model)
  const canLocal = canConnect && local?.[id]?.managed_setup === true
  const more = EXECUTOR_CATALOG.filter(({ id }) => !entries.some(e => e.value === id))
  const refreshSpin = useFullTurnSpin(pending || loading, 640)
  const manualRefresh = useRef(false)
  useEffect(() => {
    if (!pending && !loading && manualRefresh.current) {
      manualRefresh.current = false
      pushStatusToast(failed ? '工作机检查失败' : '工作机状态已更新', failed ? 'danger' : 'ok', 2600)
    }
  }, [failed, loading, pending])
  const headline = report.state === 'failed' ? (connected ? '控制面检查失败' : '控制面连接中断')
    : report.state === 'checking' ? labels.checking
      : report.state === 'ready' ? '已接入 Pivot'
        : unselectedOnline && !report.tool && !report.model ? `已连接 ${onlineCount} 台设备`
          : detection.waiting ? '工作机未启动或未上报'
            : report.tool ? '缺少执行工具'
              : report.model ? '缺少已验证模型'
                : report.node ? '工作机未启动或未上报' : labels.missing
  const tone = failed ? 'danger' : pending ? 'wait' : report.state === 'ready' ? 'ok' : 'wait'
  return (
    <section className="worker-guide p2-worker-guide" tabIndex={-1} data-worker-guide="" data-guide-state={report.state} aria-label="环境检查">
      <header className="worker-guide__head">
        <div className="worker-guide__heading">
          <h2>环境检查</h2>
          <p>检查工具、模型与设备连接状态。</p>
        </div>
        <div className="worker-guide__head-actions">
          {onOpenDailyConfig && (
            <button type="button" className="worker-guide__quick-config" data-quick-config=""
              aria-label="在对话中快捷配置 Agent"
              onClick={() => onOpenDailyConfig()}>
              <MessageSquare size={15} aria-hidden="true" />
              对话协助
            </button>
          )}
          <button type="button" className="worker-guide__check" data-worker-check="" aria-label="重新检查工作机接入状态"
            aria-busy={pending || loading} onClick={() => { manualRefresh.current = true; refreshSpin.trigger(); check() }} disabled={pending || loading || failure}>
            <RefreshCw size={16} aria-hidden="true" className={refreshSpin.spinning ? 'craft-spin-turn' : undefined} />
            {pending ? '检查中…' : '重新检查'}
          </button>
        </div>
      </header>
      <div className="worker-guide__fields">
        <label>目标设备{picker}</label>
        <label>执行工具
          {entries.length > 1
            ? <AppearanceSelect ariaLabel="执行工具" value={id} options={entries} onChange={setChoice} />
            : <output aria-label="执行工具">{tool?.label ?? (loading ? '正在读取…' : '暂无可用工具')}</output>}
        </label>
      </div>
      <div role="status" aria-live="polite" aria-busy={pending} className="worker-guide__result" data-tone={tone} aria-atomic="true">
        <div className="worker-guide__result-head">
          <span className="worker-guide__result-dot" aria-hidden="true" />
          <strong>{report.state === 'ready' && !system ? '已接入 Pivot · 系统未核验' : headline}</strong>
        </div>
        {!failed && !pending && <p data-worker-system="">
          {!target
            ? unselectedOnline
              ? `当前有 ${onlineCount} 台设备在线，可在上方「目标设备」切换查看。`
              : '工作机启动后会自动识别 macOS 或 Linux。完成配置后请重新检查。'
            : report.state === 'ready'
              ? system ? `节点已接入 Pivot，上报系统为 ${system}。能否接单取决于任务要求。` : '节点已接入 Pivot，但暂无有效的系统上报。'
              : report.node ?? report.tool ?? report.model ?? '尚未完成接入检查。'}
        </p>}
        {failed ? <p className="worker-guide__error"><ShieldAlert size={16} aria-hidden="true" />{!connected ? '控制面已断线，请恢复连接后重新检查。' : failure ? '控制面检查失败，请恢复连接后重新读取档案。' : '无法获取检测结果，请检查连接后重试。'}</p>
          : !pending && <ol className="worker-guide__steps">
            {steps.map(({ key, name, issue, ok }, i) => (
              <li key={key} data-guide-step={key} data-ok={issue ? 'false' : 'true'}>
                <span className="worker-guide__step-mark" aria-hidden="true">{issue ? i + 1 : <Check size={16} />}</span>
                <b>{name}</b>
                <span>{issue ?? ok}</span>
              </li>
            ))}
          </ol>}
      </div>
      {!pending && !failed && <div className="worker-guide__actions">
        {needsModel && <button type="button" className="worker-guide__btn" aria-label="前往模型目录配置执行模型" onClick={() => {
          document.querySelector<HTMLButtonElement>('.brain-card [aria-label="刷新模型目录"]')?.focus()
        }}>前往模型目录</button>}
        {canLocal && <button type="button" className="worker-guide__btn worker-guide__btn--primary" aria-label="连接控制服务所在的本机工作机" data-guide-connect="local"
          onClick={() => onConfigure(id, 'local')}>连接本机</button>}
        {tool && !canLocal && (needsInstall || !needsModel) && <button type="button" className="worker-guide__btn" aria-label={needsInstall ? `查看 ${tool.label} 安装指引` : `打开 ${tool.label} 配置`} onClick={() => onConfigure(id)}>
          {needsInstall ? '查看安装指引' : '查看配置'}
        </button>}
        {canConnect && <button type="button" className="worker-guide__btn" aria-label="生成远程工作机接入说明" data-guide-connect="remote"
          onClick={() => onConfigure(id, 'remote')}>接入远程节点</button>}
        <small>{target ? '只核对上报与控制面目录，未验证授权、推理或接单。' : '控制服务所在机器可能不是当前设备；一键配置仅在受信本机主人工作台可用。'}</small>
      </div>}
      {more.length > 0 && <details className="worker-guide__more">
        <summary>其他工具与支持情况</summary>
        <p>Claude Code、Codex、Pi 支持经本机 Magpie 一键安装与接入；Cursor CLI 需先完成 Cursor 登录。</p>
        <ul>{more.map(({ id, label, group }) => <li key={id}>
          <span>{label}</span>
          <span>{group === 'worker' && profiles?.known_classes.includes(id) ? '待适配' : '尚未接入'}</span>
        </li>)}</ul>
      </details>}
    </section>
  )
}
