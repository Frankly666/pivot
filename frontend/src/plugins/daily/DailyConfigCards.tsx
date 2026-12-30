import { useEffect, useId, useState } from 'react'
import {
  AlertCircle, ArrowRight, Brain, Check, ChevronRight, FileCode2,
  ListTodo, Loader2, Monitor, Search, ServerCog, SlidersHorizontal, Wrench, X, Zap,
} from 'lucide-react'
import { ModeBadgeIcon } from '../../ui/ModeBadgeIcon'
import type { ConfigProposalBlock, ConfigTraceBlock, DailyLiveStatus, DailyMode, DailyReasoningBlock, ToolRunsBlock, TurnMetaBlock } from '../../contracts/daily'
import type { MessageDto } from '../../contracts/api'
import { StatusDot } from '../shared/PluginPage'
import { AgentCurveLoader, type AgentCurveState } from '../../ui/AgentCurveLoader'

type StarterIcon = React.ComponentType<{ readonly size?: number; readonly strokeWidth?: number; readonly className?: string; readonly 'aria-hidden'?: boolean }>

interface StarterItem {
  readonly label: string
  readonly desc: string
  readonly text: string
  readonly icon: StarterIcon
}

const STARTERS: readonly StarterItem[] = [
  { label: '诊断当前配置', desc: '检查主脑、执行器与节点状态', icon: Search, text: '检查当前主脑模型、执行器档案、在线工作机节点和能力库状态，告诉我还缺什么并给出可确认的配置建议。' },
  { label: '切换模型', desc: '查看已验证模型并切换默认', icon: SlidersHorizontal, text: '帮我查看当前可用的已验证模型，并问我要切换主脑模型还是执行器模型。' },
  { label: '管理技能与 MCP', desc: '浏览已安装能力并添加内置技能', icon: Wrench, text: '列出当前已安装的技能/MCP 和可添加的内置技能，帮我决定启用或添加哪些。' },
  { label: '接入本机工作机', desc: '校验条件并生成只读节点确认卡', icon: ServerCog, text: '检查本机工作机接入条件；如果条件满足，给我生成接入本机只读工作机的确认卡。' },
]

const CODEX_STARTERS: readonly StarterItem[] = [
  { label: '一键诊断并配置环境', desc: '检查主脑、7 个 Agent 与在线节点', icon: Zap, text: '请帮我一键检查并配置当前环境：查看主脑模型、全部 7 个官方 Agent（Claude Code / Codex / Gemini 等）、在线执行机和工作区环境，告诉我还缺什么并给出可直接确认或执行的方案。' },
  { label: '查看机器与工作区状态', desc: '检测 Node/Python/CLI 与目录文件', icon: Monitor, text: '运行命令检查工作区文件、Node/Python/Git 版本以及已安装的官方 CLI（claude、codex、gemini），并用简明表格汇报。' },
  { label: '新建办公文档 / 脚本', desc: '浏览工作区并协助创建脚本或文档', icon: FileCode2, text: '先查看当前工作区有哪些文件，然后问我需要生成什么办公文档或自动化脚本。' },
  { label: '查看当前看板任务', desc: '汇总任务进度与下一步优先项', icon: ListTodo, text: '列出当前看板上的任务状态，帮我总结下一步优先级或待处理事项。' },
]

export function DailyStarterChips({ mode, disabled, onPick }: {
  readonly mode: DailyMode
  readonly disabled?: boolean
  readonly onPick: (text: string) => void
}) {
  if (mode === 'chat') return null
  const list = mode === 'codex' ? CODEX_STARTERS : STARTERS
  return (
    <div className="daily-starters" role="group" aria-label="快捷配置指令">
      {list.map(item => {
        const Icon = item.icon
        return (
          <button key={item.label} type="button" className="daily-starter" disabled={disabled}
            onClick={() => onPick(item.text)}>
            <ModeBadgeIcon icon={Icon} size="lg" />
            <span className="daily-starter__copy">
              <strong>{item.label}</strong>
              <small>{item.desc}</small>
            </span>
          </button>
        )
      })}
    </div>
  )
}

function formatElapsed(seconds: number): string {
  if (seconds < 60) return `${seconds}s`
  return `${Math.floor(seconds / 60)}m ${seconds % 60}s`
}

function formatStepDuration(ms?: number): string | null {
  if (ms == null || !Number.isFinite(ms) || ms < 0) return null
  return ms < 1000 ? `${Math.round(ms)}ms` : `${(ms / 1000).toFixed(1)}s`
}

export function extractDailyBlocks(message: MessageDto): {
  mode?: DailyMode
  reasoning?: DailyReasoningBlock
  traces: ConfigTraceBlock[]
  toolRuns: ToolRunsBlock[]
  proposals: ConfigProposalBlock[]
  turnMeta?: TurnMetaBlock
} {
  const blocks = Array.isArray(message.blocks) ? message.blocks : []
  let mode: DailyMode | undefined
  let reasoning: DailyReasoningBlock | undefined
  let turnMeta: TurnMetaBlock | undefined
  const traces: ConfigTraceBlock[] = []
  const toolRuns: ToolRunsBlock[] = []
  const proposals: ConfigProposalBlock[] = []
  for (const raw of blocks) {
    if (!raw || typeof raw !== 'object') continue
    const block = raw as Record<string, unknown>
    if (block.kind === 'daily_mode' && (block.mode === 'codex' || block.mode === 'plan' || block.mode === 'agent' || block.mode === 'chat')) {
      mode = block.mode
    } else if (block.kind === 'reasoning' && typeof block.text === 'string' && block.text.trim()) {
      reasoning = raw as DailyReasoningBlock
    } else if (block.kind === 'turn_meta' && typeof block.worked_seconds === 'number' && Number.isFinite(block.worked_seconds)) {
      turnMeta = raw as TurnMetaBlock
    } else if (block.kind === 'config_trace' && Array.isArray(block.items)) {
      traces.push(raw as ConfigTraceBlock)
    } else if (block.kind === 'tool_runs' && Array.isArray(block.items)) {
      toolRuns.push(raw as ToolRunsBlock)
    } else if (block.kind === 'config_proposal' && typeof block.id === 'string') {
      proposals.push(raw as ConfigProposalBlock)
    }
  }
  return { mode, reasoning, traces, toolRuns, proposals, turnMeta }
}

export function DailyReasoningRow({ reasoning }: { readonly reasoning: DailyReasoningBlock }) {
  const [open, setOpen] = useState(false)
  const detailsId = useId()
  const duration = reasoning.duration_ms != null ? formatStepDuration(reasoning.duration_ms) : null
  const label = duration ? `已思考 · ${duration}` : '思考过程'
  return (
    <div className="daily-reasoning">
      <button type="button" className="daily-trace__toggle" aria-expanded={open} aria-controls={detailsId} onClick={() => setOpen(value => !value)}>
        <Brain size={14} strokeWidth={1.65} aria-hidden />
        <span>{label}</span>
        <ChevronRight size={14} aria-hidden className={`daily-disclosure-caret${open ? ' is-open' : ''}`} />
      </button>
      {open && <div id={detailsId} className="daily-reasoning__body">{reasoning.text}</div>}
    </div>
  )
}

export function DailyLiveActivity({ status, startedAt, hasStreamText, offline }: {
  readonly status: DailyLiveStatus | null
  readonly startedAt: number | null
  readonly hasStreamText?: boolean
  readonly offline?: boolean
}) {
  const [now, setNow] = useState(() => Date.now())
  const [thinkingOpen, setThinkingOpen] = useState(false)
  const thinkingId = useId()
  const stepsId = useId()
  useEffect(() => {
    if (offline) return
    const timer = setInterval(() => { if (!document.hidden) setNow(Date.now()) }, 1000)
    return () => clearInterval(timer)
  }, [offline])
  const base = startedAt && Number.isFinite(startedAt) ? startedAt : now
  const elapsed = Math.max(0, Math.floor((now - base) / 1000))
  const steps = status?.steps ?? []
  const doneSteps = steps.filter(s => s.status === 'done')
  const activeSteps = steps.filter(s => s.status !== 'done')
  const runningSteps = activeSteps.filter(s => s.status === 'running')
  const [showAllSteps, setShowAllSteps] = useState(false)
  const thinking = status?.thinking?.trim() || ''
  const label = offline
    ? '等待重连同步…'
    : runningSteps.length > 1
      ? `正在并行执行 ${runningSteps.length} 项操作…`
      : status?.label || runningSteps[0]?.label || (hasStreamText ? '正在输出回答…' : '正在连接模型…')
  const trimmedLabel = label.trim()
  const childSteps = activeSteps.filter(
    s => !(s.status === 'running' && runningSteps.length === 1 && s.label.trim() === trimmedLabel),
  )
  const visibleDoneSteps = showAllSteps ? doneSteps : doneSteps.slice(-3)
  const curveState: AgentCurveState = offline ? 'error'
    : status?.phase === 'tool_running' || hasStreamText ? 'working'
      : status?.phase === 'connecting' ? 'waiting' : 'thinking'
  return (
    <div className="daily-live" data-daily-live="" data-phase={status?.phase ?? 'connecting'} role="group" aria-label="实时状态">
      {doneSteps.length > 0 && (
        <ul className="daily-live__done-steps" aria-label="已完成步骤">
          {visibleDoneSteps.map(step => {
            const dur = formatStepDuration(step.duration_ms)
            return (
              <li key={step.id} title={step.label}>
                <span className="daily-live__done-icon" aria-hidden><Check size={12} strokeWidth={2} /></span>
                <span className="daily-live__step-label">{step.label}</span>
                {dur && <span className="daily-live__step-time">{dur}</span>}
              </li>
            )
          })}
          {doneSteps.length > 3 && <li><button type="button" className="daily-live__step-more" onClick={() => setShowAllSteps(value => !value)} aria-expanded={showAllSteps}>{showAllSteps ? '收起步骤' : `查看其余 ${doneSteps.length - 3} 步`}</button></li>}
        </ul>
      )}
      <div className="daily-live__head">
        <span className="daily-live__glyph" data-offline={offline || undefined} aria-hidden><AgentCurveLoader state={curveState} size={18} /></span>
        <span className="daily-live__label" title={label} role="status" aria-live="polite">{label}</span>
        {elapsed >= 1 && <span className="daily-live__timer">{formatElapsed(elapsed)}</span>}
      </div>
      {childSteps.length > 0 && (
        <ul id={stepsId} className="daily-live__steps" aria-label="实时执行步骤">
          {childSteps.map(step => {
            const dur = formatStepDuration(step.duration_ms)
            return (
              <li key={step.id} className="daily-live__step" data-status={step.status}>
                <span className="daily-live__step-icon" aria-hidden>{step.status === 'running' ? <Loader2 size={12} className="daily-live__spin" /> : <AlertCircle size={12} />}</span>
                <span className="daily-live__step-label">{step.label}</span>
                {dur && <span className="daily-live__step-time">{dur}</span>}
              </li>
            )
          })}
        </ul>
      )}
      {thinking && (
        <div className="daily-live__thinking">
          <button type="button" className="daily-live__thinking-toggle" aria-expanded={thinkingOpen} aria-controls={thinkingId}
            onClick={() => setThinkingOpen(value => !value)}>
            <Brain size={14} strokeWidth={1.65} aria-hidden />
            <span className="daily-live__thinking-preview">{thinkingOpen ? '收起思考过程' : thinking}</span>
            <ChevronRight size={14} aria-hidden className={`daily-disclosure-caret${thinkingOpen ? ' is-open' : ''}`} />
          </button>
          {thinkingOpen && <div id={thinkingId} className="daily-reasoning__body">{thinking}</div>}
        </div>
      )}
    </div>
  )
}

export function ConfigTraceRow({ trace }: { readonly trace: ConfigTraceBlock }) {
  const [open, setOpen] = useState(false)
  const detailsId = useId()
  if (!trace.items.length) return null
  return (
    <div className="daily-trace">
      <button type="button" className="daily-trace__toggle" aria-expanded={open} aria-controls={detailsId} onClick={() => setOpen(v => !v)}>
        <Search size={14} strokeWidth={1.65} aria-hidden />
        <span>已检查配置 · {trace.items.length} 项</span>
        <ChevronRight size={14} aria-hidden className={`daily-disclosure-caret${open ? ' is-open' : ''}`} />
      </button>
      {open && (
        <ul id={detailsId} className="daily-trace__list">
          {trace.items.map((item, idx) => <li key={`${item.tool}-${idx}`}>{item.label}</li>)}
        </ul>
      )}
    </div>
  )
}

export function ConfigProposalCard({ proposal, busy, error, onApply, onDismiss, onReconcile }: {
  readonly proposal: ConfigProposalBlock
  readonly busy?: boolean
  readonly error?: string
  readonly onApply: (id: string) => void
  readonly onDismiss: (id: string) => void
  readonly onReconcile?: (id: string, outcome: 'confirmed_applied' | 'confirmed_not_applied') => void
}) {
  const status = proposal.status
  const tone = status === 'applied' ? 'ok' : status === 'failed' || status === 'uncertain' ? 'danger' : status === 'dismissed' ? 'neutral' : 'wait'
  const label = status === 'applied' ? '已应用' : status === 'failed' ? '失败' : status === 'dismissed' ? '已取消'
    : status === 'applying' ? '执行中（待核对）' : status === 'uncertain' ? '结果未确认' : '待确认'
  const showActions = status === 'pending' || status === 'failed'
  const showReconcile = (status === 'applying' || status === 'uncertain') && !!onReconcile
  return (
    <section className="daily-proposal" data-proposal-id={proposal.id} data-proposal-status={status} aria-label={proposal.title}>
      <header className="daily-proposal__head">
        <strong>{proposal.title}</strong>
        <StatusDot tone={tone} role="status">{label}</StatusDot>
      </header>
      {proposal.summary && <p className="daily-proposal__summary">{proposal.summary}</p>}
      {proposal.changes.length > 0 && (
        <dl className="daily-proposal__diff">
          {proposal.changes.map((row, idx) => (
            <div key={`${row.field}-${idx}`} className="daily-proposal__row">
              <dt>{row.field}</dt>
              <dd>
                <span className="daily-proposal__before">{row.before}</span>
                <ArrowRight size={12} aria-hidden />
                <span className="daily-proposal__after">{row.after}</span>
              </dd>
            </div>
          ))}
        </dl>
      )}
      {status === 'applied' && proposal.result && (
        <p className="daily-proposal__note" role="status"><Check size={14} aria-hidden />{proposal.result}</p>
      )}
      {(error || ((status === 'failed' || status === 'uncertain') && proposal.error)) && (
        <p className="daily-proposal__error" role="alert"><AlertCircle size={14} aria-hidden />{error || proposal.error}</p>
      )}
      {showActions && (
        <footer className="daily-proposal__actions">
          <button type="button" className="p2p-btn p2p-btn--ghost" disabled={busy} onClick={() => onDismiss(proposal.id)}>
            <X size={14} aria-hidden />取消
          </button>
          <button type="button" className="p2p-btn p2p-btn--primary" disabled={busy} onClick={() => onApply(proposal.id)}>
            {busy ? <Loader2 size={14} className="daily-live__spin" aria-hidden /> : <Check size={14} aria-hidden />}
            {status === 'failed' ? '重试应用' : '应用变更'}
          </button>
        </footer>
      )}
      {showReconcile && (
        <footer className="daily-proposal__actions" data-reconcile-actions="">
          <button type="button" className="p2p-btn p2p-btn--ghost" disabled={busy} onClick={() => onReconcile(proposal.id, 'confirmed_not_applied')}>
            确认未生效（恢复待应用）
          </button>
          <button type="button" className="p2p-btn p2p-btn--primary" disabled={busy} onClick={() => onReconcile(proposal.id, 'confirmed_applied')}>
            {busy ? <Loader2 size={14} className="daily-live__spin" aria-hidden /> : <Check size={14} aria-hidden />}
            确认已生效
          </button>
        </footer>
      )}
    </section>
  )
}
