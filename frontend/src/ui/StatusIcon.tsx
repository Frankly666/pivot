/** Official 12px Lucide status glyphs. Status colour lives only on the icon. */
import { Check, CircleAlert, CircleDot, CircleX, ClipboardCheck, LoaderCircle, MessageCircle } from 'lucide-react'
import type { GateDto, WorkItemDto } from '../contracts/api'

export type StatusKind = 'approval' | 'review' | 'clarify' | 'running' | 'blocked' | 'done' | 'cancelled'

export function statusOf(item: WorkItemDto, gate?: GateDto): StatusKind {
  if (item.state === 'failed') return 'blocked'
  if (item.state === 'cancelled') return 'cancelled'
  if (item.state === 'done') return 'done'
  if (gate?.kind === 'approval') return 'approval'
  if (gate?.kind === 'review') return 'review'
  if (gate?.kind === 'clarify') return 'clarify'
  return 'running'
}

const GLYPHS = {
  approval: CircleDot, review: ClipboardCheck, clarify: MessageCircle, running: LoaderCircle,
  blocked: CircleAlert, done: Check, cancelled: CircleX,
} as const

export function StatusIcon({ kind }: { readonly kind: StatusKind }) {
  const Glyph = GLYPHS[kind]
  return <Glyph className="status-icon" data-status={kind} size={12} strokeWidth={1.8} aria-hidden="true" />
}

/** Short official state word shown next to the glyph. */
export function statusWord(kind: StatusKind): string {
  return {
    approval: '拍板', review: '验收', clarify: '补充', running: '进行中',
    blocked: '受阻', done: '已完成', cancelled: '已取消',
  }[kind]
}

/** Gate-derived wording stays on the detail and sheet; the silent card uses the short word. */
export function gateWord(kind: string | undefined): string | null {
  if (kind === 'approval') return '待批准'
  if (kind === 'review') return '待验收'
  if (kind === 'clarify') return '等你回答'
  return null
}
