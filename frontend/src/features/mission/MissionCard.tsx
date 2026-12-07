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
import { CardSheet } from './CardSheet'
import { cardActions, entryLabel } from './cardActions'

export interface MissionCardProps {
  readonly item: WorkItemDto
  readonly gates: readonly GateDto[]
  readonly connected: boolean
  readonly onRunAction: (action: CardAction, text?: string) => void
  readonly onOpenDetail: (item: WorkItemDto) => void
}

/** Balanced two-line body copy: split once near the middle, never orphan a single character. */
export function twoLines(text: string): readonly string[] {
  const clean = text.replace(/\s+/g, ' ').trim()
  if (clean.length <= 26) return [clean]
  const cut = Math.floor(clean.length / 2)
  let before = -1
  let after = -1
  for (const mark of ['。', '；', '，', '、', ' ']) {
    before = clean.lastIndexOf(mark, cut)
    after = clean.indexOf(mark, cut)
    if (before >= 0 || after >= 0) break
  }
  const index = after >= 0 && after <= cut + 8 ? after : before > cut - 10 ? before : cut
  return [clean.slice(0, index + 1), clean.slice(index + 1)]
}

export function MissionCard({ item, gates, connected, onRunAction, onOpenDetail }: MissionCardProps) {
  const [sheetAction, setSheetAction] = useState<CardAction | null>(null)
  const [draft, setDraft] = useState('')
  const composing = useRef(false)
  const inputRef = useRef<HTMLInputElement>(null)
  const busy = item.state === 'queued' || item.state === 'working'
  const gate = gates.find((candidate) => candidate.task_id === item.id && candidate.state === 'open')
  const actions = cardActions(item, gates)
  const commands = actions.filter((action) => action.kind === 'command')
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
            ? item.latest_result || item.next_action || '正在执行任务，等待最新结果'
            : item.latest_result || ''
  const priority = item.priority === 0 ? 'P0' : item.priority === 1 ? 'P1' : null
  const entryAction = commands.find((action) => action.kind === 'command' && (action.id.startsWith('gate:') || action.id === 'cancel'))
  // A task/gate change can invalidate an open confirmation (cancel after done, resolved gate).
  useEffect(() => {
    if (sheetAction && !commands.some((action) => action.id === sheetAction.id)) setSheetAction(null)
  }, [commands, sheetAction])
  const openSheet = (action: CardAction) => { setSheetAction(action); }
  const sendQuick = () => {
    if (!connected || busy || !draft.trim() || !quick) return
    const text = draft.trim()
    setDraft('')
    onRunAction(quick, text)
  }
  const onQuickKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    event.stopPropagation()
    if (event.nativeEvent.isComposing || composing.current || event.nativeEvent.keyCode === 229) return
    if (event.key === 'Enter' && !event.repeat) { event.preventDefault(); sendQuick() }
    if (event.key === 'Escape') { event.preventDefault(); setDraft('') }
  }
  return (
    <article className="card" data-mission-card-id={item.id} data-mission-card-state={item.state} tabIndex={0} aria-label={`查看任务：${item.goal}`} onClick={() => onOpenDetail(item)} onKeyDown={(event) => {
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
          <div className="card__body" title={summary}>{twoLines(summary).map((line, index) => <span className="card__line" key={index}>{line}</span>)}</div>
          <div className="card__entry-row">
            {entry && entryAction ? <button type="button" className="card-action card-action--default card__entry" onClick={(event) => { event.stopPropagation(); openSheet(entryAction) }}>{entry}</button> : null}
          </div>
          <div className="card__input-capsule" onClick={(event) => event.stopPropagation()}>
            <button type="button" className="capsule__clip" aria-label="添加资料" onClick={() => inputRef.current?.focus()}><ClipGlyph /></button>
            <input ref={inputRef} className="card__quick-input" aria-label={`追加指令：${item.goal}`} placeholder="追加指令，或派发后续任务…" value={draft} onChange={(event) => setDraft(event.target.value)} onCompositionStart={() => { composing.current = true }} onCompositionEnd={() => { composing.current = false }} onKeyDown={onQuickKeyDown} />
            <button type="button" className="capsule__send" aria-label={`发送：${item.goal}`} disabled={!connected || !quick || busy || !draft.trim()} onClick={sendQuick}><ArrowGlyph /></button>
          </div>
        </div>
        {sheetAction ? (
          <CardSheet
            item={item}
            gate={gate}
            actions={commands}
            initial={sheetAction}
            connected={connected}
            onRun={(action, text) => { setSheetAction(null); onRunAction(action, text) }}
            onClose={() => setSheetAction(null)}
          />
        ) : null}
      </div>
    </article>
  )
}

function ClipGlyph() {
  return <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48" /></svg>
}
function ArrowGlyph() {
  return <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 19V5M5 12l7-7 7 7" /></svg>
}
