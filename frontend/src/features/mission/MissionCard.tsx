/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__MissionCard.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:324 (data-act="settings-reset")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import type { CardAction, GateDto, WorkItemDto } from '../../contracts/api'
import { statusOf, statusWord, StatusIcon } from '../../ui/StatusIcon'
import { Terminal as TerminalIcon } from 'lucide-react'
import { ClipGlyph, SendGlyph } from '../../ui/primitives'
import { SummaryMarkdown } from '../../lib/markdown'
import { CardSheet } from './CardSheet'
import { cardActions, entryAction, entryLabel } from './cardActions'
import { AnimatePresence, cardLayout, cardPresenceMotion, motion, useReduceMotion } from './boardMotion'

export interface MissionCardProps {
  readonly item: WorkItemDto
  readonly gates: readonly GateDto[]
  readonly connected: boolean
  readonly onRunAction: (action: CardAction, text?: string) => void
  readonly onOpenDetail: (item: WorkItemDto) => void
  readonly onEnterWalker?: (item: WorkItemDto) => void
  /** SA-33: this card is the one shown in the side peek → brand selection ring (snap, no fade). */
  readonly peeked?: boolean
}

/** Balanced two-line body copy: split only at whitespace or punctuation, never inside a Latin word. */
export function twoLines(text: string): readonly string[] {
  const clean = text.replace(/\s+/g, ' ').trim()
  if (clean.length <= 26) return [clean]
  const cut = Math.floor(clean.length / 2)
  // Candidate boundaries: whitespace / punctuation, plus CJK character edges (CJK can wrap normally).
  const boundaries: number[] = []
  for (let index = 0; index < clean.length; index += 1) {
    const char = clean[index]
    if (/\s|[.,;:!?，。；、！？：·)）\]】]/u.test(char)) boundaries.push(index)
    else if (/[㐀-鿿぀-ヿ]/u.test(char)) boundaries.push(index)
  }
  if (boundaries.length === 0) return [clean]
  // Prefer the boundary closest to the middle; split AFTER that character.
  let split = boundaries.reduce((best, index) => Math.abs(index - cut) < Math.abs(best - cut) ? index : best, boundaries[0]) + 1
  // Keep both lines readable; never orphan a single character.
  split = Math.max(2, Math.min(clean.length - 2, split))
  const first = clean.slice(0, split).trim()
  const second = clean.slice(split).trim()
  return second ? [first, second] : [clean]
}

export function MissionCard({ item, gates, connected, onRunAction, onOpenDetail, onEnterWalker, peeked = false }: MissionCardProps) {
  const [sheetAction, setSheetAction] = useState<CardAction | null>(null)
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const composing = useRef(false)
  const reduce = useReduceMotion()
  const inputRef = useRef<HTMLInputElement>(null)
  const busy = item.state === 'queued' || item.state === 'working'
  const gate = gates.find((candidate) => candidate.task_id === item.id && candidate.state === 'open')
  const actions = cardActions(item, gates)
  const sheetActions = actions.filter((action) => action.kind === 'command' || action.kind === 'sheet')
  const quick = actions.find((action) => action.kind === 'followup')
  const status = statusOf(item, gate)
  const entry = entryLabel(item, gates)
  const summary = gate?.kind === 'clarify'
    ? String(gate.payload.question ?? '')
    : gate?.kind === 'approval'
      ? item.blocker || item.next_action || ''
      : gate?.kind === 'review'
        ? item.latest_result || ''
        : item.state === 'waiting' || item.state === 'failed'
          ? item.blocker || item.next_action || item.latest_result || ''
          : item.state === 'queued' || item.state === 'working'
            ? item.blocker || item.latest_result || item.next_action || '正在执行任务，等待最新结果'
            : item.latest_result || ''
  const priority = item.priority === 0 ? 'P0' : item.priority === 1 ? 'P1' : null
  const capsuleAction = entryAction(item, gates)
  // A task/gate change can invalidate an open confirmation (a resolved gate, a terminal state).
  useEffect(() => {
    if (sheetAction && !sheetActions.some((action) => action.id === sheetAction.id)) setSheetAction(null)
  }, [sheetActions, sheetAction])
  const openSheet = (action: CardAction) => { setSheetAction(action); }
  const sendQuick = () => {
    if (!connected || busy || !draft.trim() || !quick || sending) return
    const text = draft.trim()
    setDraft('')
    setSending(true)
    onRunAction(quick, text)
  }
  // Fold the press acknowledgement back into the existing pill rhythm (--dur-fast, no new spinner).
  useEffect(() => {
    if (!sending) return
    const timer = setTimeout(() => setSending(false), 120)
    return () => clearTimeout(timer)
  }, [sending])
  const onQuickKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    event.stopPropagation()
    if (event.nativeEvent.isComposing || composing.current || event.nativeEvent.keyCode === 229) return
    if (event.key === 'Enter' && !event.repeat) { event.preventDefault(); sendQuick() }
    if (event.key === 'Escape') { event.preventDefault(); setDraft('') }
  }
  return (
    <motion.article className="card" data-mission-card-id={item.id} data-mission-card-state={item.state} data-peeked={peeked ? 'true' : undefined} tabIndex={0} aria-label={`查看任务：${item.goal}`} {...cardLayout(item.id, reduce)} {...cardPresenceMotion(reduce)} onClick={() => onOpenDetail(item)} onKeyDown={(event) => {
      if (event.key === 'Enter' && event.target === event.currentTarget) { event.preventDefault(); onOpenDetail(item) }
    }}>
      <div className="card__host" data-sheet-open={sheetAction ? 'true' : 'false'}>
        <div className="card__underlay" aria-hidden={sheetAction ? 'true' : undefined}>
          <div className="card__head">
            <StatusIcon kind={status} />
            <span className="card__state">{statusWord(status)}</span>
            {priority ? <span className="card__priority">{priority}</span> : null}
          </div>
          <div className="card__goal" title={item.goal}>{item.goal}</div>
          <div className="card__body" title={summary}><SummaryMarkdown text={summary} className="card__line" /></div>
          <div className="card__entry-row">
            {onEnterWalker ? <button type="button" className="card-action card-action--default card__walker-jump" data-mission-walker-jump title="打开与该任务相同工作区的交互会话" onClick={(event) => { event.stopPropagation(); onEnterWalker(item) }}><TerminalIcon size={12} aria-hidden="true" />进入工作机…</button> : null}
            {entry && capsuleAction ? <button type="button" className={`card-action card__entry ${status === 'blocked' ? 'card-action--danger' : 'card-action--default'}`} onClick={(event) => { event.stopPropagation(); if (capsuleAction.id === 'sheet:detail') onOpenDetail(item); else openSheet(capsuleAction) }}>{entry}</button> : null}
          </div>
          <div className="card__input-capsule" onClick={(event) => event.stopPropagation()}>
            <button type="button" className="capsule__clip" aria-label="添加资料" onClick={() => inputRef.current?.focus()}><ClipGlyph /></button>
            <input ref={inputRef} className="card__quick-input" aria-label={`追加指令：${item.goal}`} placeholder="追加指令，或派发后续任务…" value={draft} onChange={(event) => setDraft(event.target.value)} onCompositionStart={() => { composing.current = true }} onCompositionEnd={() => { composing.current = false }} onKeyDown={onQuickKeyDown} />
            <button type="button" className="capsule__send" aria-label={`发送：${item.goal}`} aria-busy={sending || undefined} data-sending={sending ? 'true' : undefined} disabled={!connected || !quick || busy || !draft.trim() || sending} onClick={sendQuick}><SendGlyph /></button>
          </div>
        </div>
        <AnimatePresence>
          {sheetAction ? (
            <CardSheet
              key={sheetAction.id}
              item={item}
              gate={gate}
              actions={sheetActions}
              initial={sheetAction}
              connected={connected}
              onRun={(action, text) => { setSheetAction(null); onRunAction(action, text) }}
              onClose={() => setSheetAction(null)}
            />
          ) : null}
        </AnimatePresence>
      </div>
    </motion.article>
  )
}
