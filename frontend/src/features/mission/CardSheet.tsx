/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__CardSheet.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:903 (data-act="close-detail")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Official confirmation sheet: dimmed card underlay + almost-same-width floating sheet. */
import { useRef, useState, type KeyboardEvent } from 'react'
import type { CardAction, GateDto, WorkItemDto } from '../../contracts/api'
import { ClipGlyph, CloseGlyph } from '../../ui/primitives'
import { statusOf, statusWord, StatusIcon } from '../../ui/StatusIcon'
import { sheetKeyIntent } from './keyboardIntent'
import { armBoardCardLayoutFlying, motion, sheetPresence, useReduceMotion } from './boardMotion'

const SHEET_TITLE: Record<string, string> = {
  'gate:approve': '确认批准', 'gate:reject': '确认驳回', 'gate:accept': '确认验收',
  'gate:rework': '确认返工', 'gate:answer': '确认回答', 'sheet:supplement': '发送补充', 'sheet:detail': '查看详情',
  'task:cancel': '确认取消任务',
}
const CTA_LABEL: Record<string, string> = {
  'gate:approve': '确认批准', 'gate:reject': '确认驳回', 'gate:accept': '采纳',
  'gate:rework': '确认返工', 'gate:answer': '确认回答', 'sheet:supplement': '发送', 'sheet:detail': '查看详情',
  'task:cancel': '取消任务',
}
export function sheetTitle(action: CardAction): string { return SHEET_TITLE[action.id] ?? `确认${action.label}` }
/** 两行均衡正文只取真实投影的四字段与门禁 payload；只按空白/标点/CJK 字边界切，不切拉丁词。 */
export function twoLines(text: string): readonly string[] {
  const clean = text.replace(/\s+/g, ' ').trim()
  if (clean.length < 2) return ['确认后将继续推进这项任务。', '操作完成后不可自动撤回。']
  // Confirm-sheet short captions (e.g. 待批准) must stay one line — never mid-label split.
  if (clean.length <= 4) return [clean]
  const cut = Math.ceil(clean.length / 2)
  const boundaries: number[] = []
  for (let index = 0; index < clean.length; index += 1) {
    const char = clean[index]
    if (/\s|[.,;:!?，。；、！？：·)）\]】]/u.test(char)) boundaries.push(index)
    else if (/[㐀-鿿぀-ヿ]/u.test(char)) boundaries.push(index)
  }
  if (boundaries.length === 0) return [clean]
  let split = boundaries.reduce((best, index) => Math.abs(index - cut) < Math.abs(best - cut) ? index : best, boundaries[0]) + 1
  // Never orphan a single character on either line (blocks 待批/准).
  split = Math.max(2, Math.min(clean.length - 2, split))
  const lines = [clean.slice(0, split), clean.slice(split)].map((line) => line.trim()).filter(Boolean)
  return lines.length >= 2 ? lines : [clean]
}
function captions(action: CardAction, item: WorkItemDto, gate?: GateDto): readonly string[] {
  const question = gate?.payload && typeof gate.payload === 'object' && 'question' in gate.payload ? String(gate.payload.question ?? '') : ''
  const detail = question || item.blocker || item.latest_result || item.next_action || ''
  return twoLines(detail || `${item.goal} · ${action.label}`)
}
function ctaLabel(action: CardAction): string { return CTA_LABEL[action.id] ?? action.label }
/** `data-sheet-kind` is the style hook (mission.css keys the tall sheets on the decision): a kernel id
 * `gate:<gate_id>:<decision>` keeps the decision-only value the selectors were written for. */
function sheetKind(action: CardAction): string {
  const kernel = /^gate:.+:(approve|reject|accept|rework|answer)$/.exec(action.id)
  return kernel ? `gate:${kernel[1]}` : action.id
}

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
  const composing = useRef(false)
  const reduce = useReduceMotion()
  const presence = sheetPresence(reduce)
  const status = statusOf(item, gate)
  const priority = item.priority === 0 ? 'P0' : item.priority === 1 ? 'P1' : null
  const dangerous = action.tone === 'danger'
  const lines = captions(action, item, gate)
  const required = !!action.input && !text.trim()
  const fire = (value?: string) => {
    if (!connected || (!!action.input && !value?.trim())) return
    if (action.kind === 'sheet') { onClose(); onRun({ ...action, kind: 'followup' }, value) ; return }
    // Gate resolve remounts the card in another column — unlock overflow before the jump paints.
    if (action.id.startsWith('gate:')) armBoardCardLayoutFlying()
    onRun(action, value)
  }
  const onInputKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    const intent = sheetKeyIntent({
      key: event.key, repeat: event.repeat, isComposing: event.nativeEvent.isComposing,
      composing: composing.current, keyCode: event.nativeEvent.keyCode,
    }, connected)
    if (intent.prevent) event.preventDefault()
    if (intent.close) { event.stopPropagation(); onClose() }
    if (intent.submit) fire(text.trim() || undefined)
  }
  return (
    <motion.div className="card-sheet" role="dialog" aria-label={sheetTitle(action)} data-sheet-kind={sheetKind(action)} {...presence} onClick={(event) => event.stopPropagation()}>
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
          <input value={text} placeholder={action.input?.placeholder ?? '补充说明…'} aria-label="补充说明" onChange={(event) => setText(event.target.value)} onCompositionStart={() => { composing.current = true }} onCompositionEnd={() => { composing.current = false }} onKeyDown={onInputKeyDown} />
        </div>
        <button type="button" className={`card-action card-sheet__cta ${dangerous ? 'card-action--danger' : 'card-action--primary'}`} disabled={!connected || required} onClick={() => fire(text.trim() || undefined)}>{ctaLabel(action)}</button>
      </div>
      {actions.length > 1 ? (
        <div className="card-sheet__alternates" aria-label="其他操作">
          {actions.filter((other) => other.id !== action.id).map((other) => (
            <button type="button" key={other.id} className="card-sheet__alternate" onClick={() => { setAction(other); setText('') }}>{sheetTitle(other)}</button>
          ))}
        </div>
      ) : null}
      {action.input ? <p className="card-sheet__hint">在左下输入框填写{action.kind === 'sheet' ? '补充说明' : action.label}内容</p> : null}
    </motion.div>
  )
}
