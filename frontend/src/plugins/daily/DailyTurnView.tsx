import { useId, useState } from 'react'
import { ChevronRight, Pencil, RotateCcw } from 'lucide-react'
import type { MessageDto } from '../../contracts/api'
import type { Thread } from '../../contracts/daily'
import { CopyButton } from '../../features/mission/CopyButton'
import { OrcaMessageRow } from '../../features/mission/OrcaMessageRow'
import { attachmentTitles } from '../../features/mission/orcaChatMessages'
import { ConfigProposalCard, ConfigTraceRow, DailyReasoningRow, extractDailyBlocks } from './DailyConfigCards'
import { ToolRunsRow } from './DailyToolCards'

export interface DailyTurn {
  readonly id: string
  readonly user?: MessageDto
  readonly assistant?: MessageDto
}

export interface DailyDisclosures {
  read: (key: string) => boolean | undefined
  write: (key: string, open: boolean) => void
}

export function groupDailyTurns(messages: readonly MessageDto[]): readonly DailyTurn[] {
  const turns: DailyTurn[] = []
  for (const message of messages) {
    if (message.role === 'user') {
      turns.push({ id: message.id, user: message })
      continue
    }
    const last = turns[turns.length - 1]
    if (last && !last.assistant && (!message.turn_id || !last.user?.turn_id || message.turn_id === last.user.turn_id)) {
      turns[turns.length - 1] = { ...last, assistant: message }
    } else {
      turns.push({ id: message.id, assistant: message })
    }
  }
  return turns
}

export interface ThreadGroup {
  readonly label: string
  readonly items: readonly Thread[]
}

export function groupDailyThreads(threads: readonly Thread[], nowMs = Date.now()): readonly ThreadGroup[] {
  const today = new Date(nowMs)
  const startToday = new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime()
  const startYesterday = startToday - 86_400_000
  const buckets: { today: Thread[]; yesterday: Thread[]; earlier: Thread[] } = {
    today: [],
    yesterday: [],
    earlier: [],
  }
  for (const thread of threads) {
    const stamp = Date.parse(thread.updated_at)
    if (Number.isFinite(stamp) && stamp >= startToday) buckets.today.push(thread)
    else if (Number.isFinite(stamp) && stamp >= startYesterday) buckets.yesterday.push(thread)
    else buckets.earlier.push(thread)
  }
  return [
    { label: '今天', items: buckets.today },
    { label: '昨天', items: buckets.yesterday },
    { label: '更早', items: buckets.earlier },
  ].filter(group => group.items.length > 0)
}

function formatWorked(seconds: number): string {
  if (seconds <= 0) return '用时不到 1 秒'
  if (seconds < 60) return `已工作 ${seconds} 秒`
  const mins = Math.floor(seconds / 60)
  const rem = seconds % 60
  return rem ? `已工作 ${mins} 分 ${rem} 秒` : `已工作 ${mins} 分钟`
}

function summarizeWork(meta: ReturnType<typeof extractDailyBlocks>): string {
  const parts: string[] = []
  let cmds = 0, reads = 0, writes = 0, lists = 0, searches = 0, tasks = 0
  for (const block of meta.toolRuns) {
    for (const item of block.items) {
      if (item.kind === 'command') cmds += 1
      else if (item.kind === 'read_file') reads += 1
      else if (item.kind === 'write_file') writes += 1
      else if (item.kind === 'list_files') lists += 1
      else if (item.kind === 'search') searches += 1
      else if (item.kind === 'tasks') tasks += 1
    }
  }
  const traceCount = meta.traces.reduce((n, t) => n + t.items.length, 0)
  if (cmds) parts.push(`运行 ${cmds} 条命令`)
  if (reads) parts.push(`读取 ${reads} 个文件`)
  if (writes) parts.push(`写入 ${writes} 个文件`)
  if (lists) parts.push(`查看 ${lists} 个目录`)
  if (searches) parts.push(`搜索 ${searches} 次`)
  if (tasks) parts.push(`操作 ${tasks} 次任务`)
  if (traceCount) parts.push(`检查 ${traceCount} 项配置`)
  return parts.slice(0, 3).join('、')
}

function resolveWorkedSeconds(turn: DailyTurn, metaSeconds?: number): number | null {
  if (typeof metaSeconds === 'number' && Number.isFinite(metaSeconds) && metaSeconds >= 0) {
    return Math.round(metaSeconds)
  }
  if (!turn.user || !turn.assistant) return null
  const start = Date.parse(turn.user.created_at)
  const end = Date.parse(turn.assistant.created_at)
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return null
  return Math.round((end - start) / 1000)
}

export function DailyTurnView({
  turn,
  cloud,
  isLatest = false,
  disclosures,
  proposalBusy,
  proposalError,
  onApplyProposal,
  onDismissProposal,
  onReconcileProposal,
  onReedit,
  onRetry,
}: {
  readonly turn: DailyTurn
  readonly cloud: boolean
  readonly isLatest?: boolean
  readonly disclosures?: DailyDisclosures
  readonly proposalBusy: Readonly<Record<string, boolean>>
  readonly proposalError: Readonly<Record<string, string>>
  readonly onApplyProposal: (id: string) => void
  readonly onDismissProposal: (id: string) => void
  readonly onReconcileProposal: (id: string, outcome: 'confirmed_applied' | 'confirmed_not_applied') => void
  readonly onReedit: (text: string) => void
  readonly onRetry?: (text: string) => void
}) {
  const { user, assistant } = turn
  const meta = assistant && !cloud
    ? extractDailyBlocks(assistant)
    : { mode: undefined, reasoning: undefined, traces: [], toolRuns: [], proposals: [], turnMeta: undefined }
  const hasFoldable = Boolean(meta.reasoning || meta.traces.length > 0 || meta.toolRuns.length > 0)
  const hasError = meta.toolRuns.some(block => block.items.some(item => !item.ok))
  const foldKey = `turn:${turn.id}`
  const [localOpen, setLocalOpen] = useState(hasError)
  const workOpen = disclosures ? (disclosures.read(foldKey) ?? hasError) : localOpen
  const toggleWork = () => {
    const next = !workOpen
    if (disclosures) disclosures.write(foldKey, next)
    else setLocalOpen(next)
  }
  const foldId = useId()
  const worked = assistant ? resolveWorkedSeconds(turn, meta.turnMeta?.worked_seconds) : null
  const isSettled = Boolean(assistant && assistant.status !== 'pending' && assistant.status !== 'processing')
  const showFoldBar = !cloud && isSettled && hasFoldable
  const workDigest = showFoldBar ? summarizeWork(meta) : ''
  const foldTitle = worked != null
    ? (workDigest ? `${formatWorked(worked)} · ${workDigest}` : formatWorked(worked))
    : (workDigest || '查看执行过程')
  const retryText = user?.text?.trim() || ''

  return (
    <section className="daily-turn" data-daily-turn={turn.id} data-latest={isLatest ? 'true' : undefined}>
      {user && (
        <article data-role="user">
          <OrcaMessageRow
            message={{
              id: user.id,
              role: user.role,
              text: user.text,
              turnId: user.turn_id,
              delivery: user.status,
              timestamp: Date.parse(user.created_at),
              tools: [],
              attachmentTitles: attachmentTitles(user),
            }}
          />
          {user.status === 'failed' ? (
            <div className="daily-msg-actions is-visible" data-failed-actions="">
              {onRetry && retryText && (
                <button type="button" className="daily-msg-action is-danger" onClick={() => onRetry(retryText)}>
                  <RotateCcw size={12} aria-hidden />重试
                </button>
              )}
              <button type="button" className="daily-msg-action" onClick={() => onReedit(user.text)}>
                <Pencil size={12} aria-hidden />重新编辑
              </button>
            </div>
          ) : (
            user.text.trim() && (
              <div className="daily-msg-actions daily-msg-actions--user" data-user-actions="">
                <CopyButton className="daily-msg-action" text={user.text} label="复制提问" copiedLabel="已复制" />
                <button type="button" className="daily-msg-action" onClick={() => onReedit(user.text)} aria-label="编辑并填入输入框" title="编辑并填入输入框">
                  <Pencil size={12} aria-hidden /><span>编辑</span>
                </button>
              </div>
            )
          )}
        </article>
      )}

      {showFoldBar && (
        <div className="daily-turn__fold">
          <button
            type="button"
            className="daily-turn__status"
            aria-expanded={workOpen}
            aria-controls={foldId}
            data-daily-turn-fold=""
            onClick={toggleWork}
          >
            <span>{foldTitle}</span>
            <ChevronRight
              size={14}
              aria-hidden
              className={`daily-turn__caret${workOpen ? ' is-open' : ''}`}
            />
          </button>
          {workOpen && (
            <div id={foldId} className="daily-turn__process">
              {meta.reasoning && <DailyReasoningRow reasoning={meta.reasoning} />}
              {meta.toolRuns.map((run, idx) => <ToolRunsRow key={`tr-${idx}`} block={run} />)}
              {meta.traces.map((trace, idx) => <ConfigTraceRow key={`t-${idx}`} trace={trace} />)}
            </div>
          )}
        </div>
      )}

      {assistant && (
        <article data-role="assistant">
          <OrcaMessageRow
            hideCopy
            message={{
              id: assistant.id,
              role: assistant.role,
              text: assistant.text,
              turnId: assistant.turn_id,
              delivery: assistant.status,
              timestamp: Date.parse(assistant.created_at),
              tools: [],
              attachmentTitles: attachmentTitles(assistant),
            }}
          />
          {meta.proposals.map(proposal => (
            <ConfigProposalCard
              key={proposal.id}
              proposal={proposal}
              busy={!!proposalBusy[proposal.id]}
              error={proposalError[proposal.id]}
              onApply={onApplyProposal}
              onDismiss={onDismissProposal}
              onReconcile={onReconcileProposal}
            />
          ))}
          {isSettled && (assistant.text.trim() || (onRetry && retryText)) && (
            <div className="daily-msg-actions" data-assistant-actions="">
              {assistant.text.trim() && (
                <CopyButton className="daily-msg-action" text={assistant.text} label="复制回答" copiedLabel="已复制" />
              )}
              {onRetry && retryText && (
                <button type="button" className="daily-msg-action" onClick={() => onRetry(retryText)}>
                  <RotateCcw size={12} aria-hidden /><span>重新生成</span>
                </button>
              )}
              {!showFoldBar && worked != null && worked > 0 && (
                <span className="daily-msg-meta">{formatWorked(worked)}</span>
              )}
            </div>
          )}
        </article>
      )}
    </section>
  )
}
