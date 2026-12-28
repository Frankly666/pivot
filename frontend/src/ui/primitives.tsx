/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-ui__primitives.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:322 (data-act="close-settings")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Minimal UI primitives: buttons, icons, modals (zero business terms). */

import type { ButtonHTMLAttributes, ReactNode, Ref } from 'react'
import {
  Archive,
  ArrowUp,
  Check,
  ChevronDown,
  ChevronUp,
  Ellipsis,
  Moon,
  Palette,
  Paperclip,
  Pause,
  Play,
  Search,
  Settings,
  StickyNote,
  Sun,
  X,
} from 'lucide-react'

import { SuperAgentMark } from './PivotBrandMarks'

/** Brand mark: unified closed symmetric Calibre loop (never a four-point star). */
export function PivotMark() {
  return <SuperAgentMark size={18} strokeWidth={1.9} />
}

export const SearchGlyph = () => <Search size={13} aria-hidden="true" />
export const SendGlyph = () => <ArrowUp size={15} aria-hidden="true" />
export const SettingsGlyph = () => <Settings size={14} aria-hidden="true" />
export const CloseGlyph = () => <X size={14} aria-hidden="true" />
export const ChevronDownGlyph = () => <ChevronDown size={12} aria-hidden="true" />
export const ChevronUpGlyph = () => <ChevronUp size={12} aria-hidden="true" />
export const CheckGlyph = () => <Check size={12} aria-hidden="true" />
export const PauseGlyph = () => <Pause size={12} aria-hidden="true" />
export const PlayGlyph = () => <Play size={12} aria-hidden="true" />
export const ArchiveGlyph = () => <Archive size={12} aria-hidden="true" />
export const NoteGlyph = () => <StickyNote size={18} aria-hidden="true" />
export const SunGlyph = () => <Sun size={18} aria-hidden="true" />
export const MoonGlyph = () => <Moon size={18} aria-hidden="true" />
export const PaletteGlyph = () => <Palette size={18} aria-hidden="true" />
export const ClipGlyph = () => <Paperclip size={13} aria-hidden="true" />
export const MoreGlyph = () => <Ellipsis size={18} aria-hidden="true" />

export function Button({
  tone = 'default',
  className = '',
  children,
  ref,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  tone?: 'default' | 'primary' | 'warning'
  children: ReactNode
  ref?: Ref<HTMLButtonElement>
}) {
  const toneCls = tone === 'primary' ? 'is-primary' : tone === 'warning' ? 'is-warning' : ''
  return (
    <button ref={ref} type="button" className={`pivot-btn ${toneCls} ${className}`.trim()} {...rest}>
      {children}
    </button>
  )
}
