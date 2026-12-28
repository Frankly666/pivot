/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-ui__StatusIcon.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:668 (data-act="att-retry")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Official 12px Lucide status glyphs. Status colour lives only on the icon. */
import { Check, CircleAlert, CircleDot, CircleX, ClipboardCheck, LoaderCircle, MessageCircle } from 'lucide-react'
import type { GateDto, WorkItemDto } from '../contracts/api'
import { isBlocked } from '../lib/missionCounts'

export type StatusKind = 'approval' | 'review' | 'clarify' | 'running' | 'blocked' | 'done' | 'failed' | 'cancelled'

/** 受阻 is ONLY a non-terminal card status (isBlocked); terminal failures are 已失败 / archived. */
export function statusOf(item: WorkItemDto, gate?: GateDto): StatusKind {
  if (isBlocked(item)) return 'blocked'
  if (item.state === 'failed') return 'failed'
  if (item.state === 'cancelled') return 'cancelled'
  if (item.state === 'done') return 'done'
  if (gate?.kind === 'approval') return 'approval'
  if (gate?.kind === 'review') return 'review'
  if (gate?.kind === 'clarify') return 'clarify'
  return 'running'
}

const GLYPHS = {
  approval: CircleDot, review: ClipboardCheck, clarify: MessageCircle, running: LoaderCircle,
  blocked: CircleAlert, done: Check, failed: CircleX, cancelled: CircleX,
} as const

export function StatusIcon({ kind }: { readonly kind: StatusKind }) {
  const Glyph = GLYPHS[kind]
  const icon = <Glyph className="status-icon" data-status={kind} size={12} strokeWidth={1.8} aria-hidden="true" />
  return kind === 'running' ? <span className="status-icon-spin" aria-hidden="true">{icon}</span> : icon
}

/** Short official state word shown next to the glyph. */
export function statusWord(kind: StatusKind): string {
  return {
    approval: '拍板', review: '验收', clarify: '补充', running: '进行中',
    blocked: '受阻', done: '已完成', failed: '已失败', cancelled: '已取消',
  }[kind]
}

/** Gate-derived wording stays on the detail and sheet; the silent card uses the short word. */
export function gateWord(kind: string | undefined): string | null {
  if (kind === 'approval') return '待批准'
  if (kind === 'review') return '待验收'
  if (kind === 'clarify') return '等你回答'
  return null
}
