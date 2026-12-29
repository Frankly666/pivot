import { ExternalLink, RefreshCw } from 'lucide-react'
import ExecutorAgentIcon from './ExecutorAgentIcon'
import { GUIDES } from './executorCatalog'
import { EXECUTOR_STATE_LABEL, FUTURE_PRESETS, REASON_DETAIL, WORKER_PRESETS, formatTime, type ExecutorStatus } from './cloudSetupModel'

export function CloudExecutorGuide({
  confirmedExecutors, executorPending, executorStateKey, executorStateLabel, executorSummary, onRecheck,
}: {
  readonly confirmedExecutors?: ExecutorStatus
  readonly executorPending: boolean
  readonly executorStateKey: string
  readonly executorStateLabel: string
  readonly executorSummary: string
  readonly onRecheck: () => void
}) {
  return <div className="cloud-setup__group cloud-setup__agent-guide p2-cloud__card p2-cloud__steps" data-executor-guide="" aria-label="执行节点与 Agent">
    <section className="cloud-setup__step" data-cloud-step="status" aria-labelledby="cloud-executor-status">
      <div className="cloud-setup__step-head"><span className="cloud-setup__step-index" aria-hidden="true">1</span><div className="cloud-setup__step-title"><h3 id="cloud-executor-status">节点状态</h3><p>{executorSummary}</p><p className="cloud-setup__hint">未配置仅表示尚未看到节点登记记录，不代表服务器未安装 CLI。</p></div><span className={`cloud-setup__state${confirmedExecutors?.state === 'online' ? ' is-online' : ''}`} data-executor-state={executorStateKey} role="status" aria-live="polite"><i className="p2-cloud__state-dot" aria-hidden="true" />{executorStateLabel}</span></div>
      {confirmedExecutors && <><dl className="cloud-setup__counts" aria-label="节点统计"><div><dt>已登记</dt><dd>{confirmedExecutors.nodes.total}</dd></div><div><dt>已在线</dt><dd>{confirmedExecutors.nodes.online}</dd></div><div><dt>待上报</dt><dd>{confirmedExecutors.nodes.pending_report}</dd></div><div><dt>陈旧</dt><dd>{confirmedExecutors.nodes.stale}</dd></div><div><dt>已暂停</dt><dd>{confirmedExecutors.nodes.paused}</dd></div><div><dt>已撤销</dt><dd>{confirmedExecutors.nodes.revoked}</dd></div><div><dt>无法归类</dt><dd>{confirmedExecutors.nodes.unclassified}</dd></div></dl>{confirmedExecutors.nodes.unclassified > 0 && <p className="cloud-setup__hint">未报告固定工具类的节点不会点亮任何 Agent。</p>}{confirmedExecutors.last_report_at && <p className="cloud-setup__meta">最近有效上报：<time dateTime={confirmedExecutors.last_report_at}>{formatTime(confirmedExecutors.last_report_at)}</time></p>}</>}
    </section>
    <section className="cloud-setup__step" data-cloud-step="presets" aria-labelledby="cloud-executor-presets">
      <div className="cloud-setup__step-head"><span className="cloud-setup__step-index" aria-hidden="true">2</span><div className="cloud-setup__step-title"><h3 id="cloud-executor-presets">官方预设</h3><p>Claude Code 是当前唯一内置适配器；其他预设需要节点实际报告对应适配器，未来类标尚未接入。</p></div></div>
      <div className="cloud-setup__presets">{WORKER_PRESETS.map(entry => { const guide = GUIDES[entry.id]; const item = confirmedExecutors?.executors.find(executor => executor.id === entry.id); const presetState = item?.state ?? 'unknown'; const presetLabel = item ? EXECUTOR_STATE_LABEL[item.state] : '状态未确认'; const presetNote = entry.id === 'claude-code' ? '唯一内置适配器' : item?.state === 'online' ? '非内置预设 · 节点已实报' : '非内置预设 · 待节点实报'; const presetDetail = !item ? '状态未确认，请重新检查。' : item.state === 'online' ? '最近 90 秒内有效上报，并报告了对应适配器。' : REASON_DETAIL[item.reason ?? 'pending_report']; return <article className="cloud-setup__preset" key={entry.id} data-preset={entry.id} data-preset-state={presetState}><div className="cloud-setup__preset-head"><ExecutorAgentIcon executorClass={entry.id} size={28} /><div className="cloud-setup__preset-title"><h4>{entry.label}</h4>{guide && <p>{guide.use}</p>}</div><span className="cloud-setup__preset-state">{presetLabel}</span></div><p className="cloud-setup__preset-note">{presetNote}</p><p className="cloud-setup__preset-detail">{presetDetail}</p>{item?.last_report_at && <p className="cloud-setup__preset-detail">最近有效上报：<time dateTime={item.last_report_at}>{formatTime(item.last_report_at)}</time></p>}{guide && <div className="cloud-setup__preset-links"><a href={guide.url} target="_blank" rel="noopener noreferrer">官方安装指南 <ExternalLink size={16} aria-hidden="true" /></a><code>{guide.command} --version</code></div>}</article> })}</div>
      {FUTURE_PRESETS.length > 0 && <div className="cloud-setup__future"><h4>未来预设</h4><ul>{FUTURE_PRESETS.map(entry => <li key={entry.id} data-future-preset={entry.id}><b>{entry.label}</b><span>未来类标 · 尚未接入</span></li>)}</ul></div>}
    </section>
    <section className="cloud-setup__step" data-cloud-step="terminal" aria-labelledby="cloud-executor-terminal">
      <div className="cloud-setup__step-head"><span className="cloud-setup__step-index" aria-hidden="true">3</span><div className="cloud-setup__step-title"><h3 id="cloud-executor-terminal">服务器终端准备</h3><p>请在服务器的受信终端中自行核对 CLI 版本并完成已批准的主机接入流程。此页面不连接服务器 Shell，不生成主机接入说明，也不会自动安装或登记节点。</p></div></div>
      <ul className="cloud-setup__checks" aria-label="固定版本检查">{WORKER_PRESETS.map(entry => { const guide = GUIDES[entry.id]; return guide ? <li key={entry.id}><span>{entry.label}（{entry.id === 'claude-code' ? '内置适配器' : '待节点实报'}）</span><code>{guide.command} --version</code></li> : null })}</ul>
      <p>以上是固定版本检查示例，不会由本页执行。确认 CLI 可用后，请按受批准的主机接入流程登记节点并启动 Worker；完成后重新检查，上方会读取真实节点状态。</p>
    </section>
    <section className="cloud-setup__step cloud-setup__recheck" data-cloud-step="recheck" aria-labelledby="cloud-executor-recheck"><div><div className="cloud-setup__step-head"><span className="cloud-setup__step-index" aria-hidden="true">4</span><div className="cloud-setup__step-title"><h3 id="cloud-executor-recheck">重新检查</h3><p>重新读取现有节点登记与最近上报。只读检查，不写库、不探测、不派发任务，也不调用模型。</p></div></div>{confirmedExecutors && <p className="cloud-setup__meta">上次检查：<time dateTime={confirmedExecutors.checked_at}>{formatTime(confirmedExecutors.checked_at)}</time></p>}</div><button type="button" className="p2-cloud__btn" data-executor-check="" aria-label="重新检查" aria-busy={executorPending} disabled={executorPending} onClick={onRecheck}><RefreshCw size={16} aria-hidden="true" className={executorPending ? 'animate-spin' : undefined} />{executorPending ? '检查中…' : '重新检查'}</button></section>
  </div>
}
