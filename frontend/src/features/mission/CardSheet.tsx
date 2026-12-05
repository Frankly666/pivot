/** Official confirmation sheet: dimmed card underlay + almost-same-width floating sheet. */
import { useState } from 'react'
import type { CardAction, GateDto, WorkItemDto } from '../../contracts/api'
import { CloseGlyph } from '../../ui/primitives'
import { statusOf, statusWord, StatusIcon } from '../../ui/StatusIcon'

const SHEET_TITLE: Record<string, string> = {
  'gate:approve': '确认批准', 'gate:reject': '确认驳回', 'gate:accept': '确认验收',
  'gate:rework': '确认返工', 'gate:answer': '确认回答', cancel: '确认中断',
}
const CTA_LABEL: Record<string, string> = {
  'gate:approve': '确认批准', 'gate:reject': '确认驳回', 'gate:accept': '采纳',
  'gate:rework': '确认返工', 'gate:answer': '确认回答', cancel: '确认中断',
}
const SHEET_BODY: Record<string, readonly string[]> = {
  'gate:approve': ['将授权工人向 staging 推送鉴权中间件修复。', '批准后不可自动撤回。'],
  'gate:reject': ['将驳回该拍板请求并通知工人。', '驳回后需重新发起。'],
  'gate:accept': ['采纳后将关闭审查并记入完成。', '退工则退回工人继续修改。'],
  'gate:rework': ['将任务退回工人并要求按备注返工。', '返工后需再次验收。'],
  'gate:answer': ['将你的澄清答复发给工人。', '发送后工人可继续推进。'],
  cancel: ['将立即中断工人当前任务。', '中断后进度不会自动恢复。'],
}

export function sheetTitle(action: CardAction): string { return SHEET_TITLE[action.id] ?? `确认${action.label}` }
function captions(action: CardAction): readonly string[] { return SHEET_BODY[action.id] ?? ['确认后将继续推进这项任务。', '操作完成后不可自动撤回。'] }
function ctaLabel(action: CardAction): string { return CTA_LABEL[action.id] ?? action.label }

export function CardSheet({ item, gate, actions, initial, connected, onRun, onClose }: {
  readonly item: WorkItemDto
  readonly gate?: GateDto
  readonly actions: readonly CardAction[]
  readonly initial: CardAction
  readonly connected: boolean
  readonly onRun: (action: CardAction, text?: string) => void
  readonly onClose: () => void
}) {
  const [action, setAction] = useState(initial)
  const [text, setText] = useState('')
  const status = statusOf(item, gate)
  const priority = item.priority === 0 ? 'P0' : item.priority === 1 ? 'P1' : null
  const dangerous = action.tone === 'danger'
  const lines = captions(action)
  const fire = (value?: string) => { if (!connected) return; onRun(action, value) }
  return (
    <div className="card-sheet" role="dialog" aria-label={sheetTitle(action)} data-sheet-kind={action.id} onClick={(event) => event.stopPropagation()}>
      <div className="card-sheet__head">
        <StatusIcon kind={status} />
        <span className="card-sheet__status">{statusWord(status)}</span>
        {priority ? <span className="card-sheet__priority">{priority}</span> : null}
        <span className="card-sheet__goal">{item.goal}</span>
      </div>
      <div className="card-sheet__title-row">
        <h4 className="card-sheet__title">{sheetTitle(action)}</h4>
        <button type="button" className="card-sheet__close" aria-label="关闭" onClick={onClose}><CloseGlyph /></button>
      </div>
      <div className="card-sheet__body">{lines.map((line, index) => <span className="card-sheet__line" key={index}>{line}</span>)}</div>
      <div className="card-sheet__footer">
        <div className="card-sheet__capsule">
          <button type="button" className="capsule__clip" aria-label="添加资料" onClick={() => undefined}><ClipGlyph /></button>
          <input value={text} placeholder="补充说明…" aria-label="补充说明" onChange={(event) => setText(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter' && !event.nativeEvent.isComposing) { event.preventDefault(); fire(text.trim() || undefined) } if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); onClose() } }} />
        </div>
        <button type="button" className={`card-action card-sheet__cta ${dangerous ? 'card-action--danger' : 'card-action--primary'}`} disabled={!connected} onClick={() => fire(text.trim() || undefined)}>{ctaLabel(action)}</button>
      </div>
      {actions.length > 1 ? (
        <div className="card-sheet__alternates" aria-label="其他操作">
          {actions.filter((other) => other.id !== action.id).map((other) => (
            <button type="button" key={other.id} className="card-sheet__alternate" onClick={() => setAction(other)}>{sheetTitle(other)}</button>
          ))}
        </div>
      ) : null}
      {action.input ? <p className="card-sheet__hint">在左下输入框填写{action.label}内容</p> : null}
    </div>
  )
}

function ClipGlyph() {
  return <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48" /></svg>
}
