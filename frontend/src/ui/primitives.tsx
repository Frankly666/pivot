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

/** Brand mark: the four-point spark from the design (nodes 3-2 / 3-7). */
export function PivotMark() {
  return (
    <svg viewBox="0 0 23 23" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M11.5 2.875L13.8958 9.10417L20.125 11.5L13.8958 13.8958L11.5 20.125L9.10417 13.8958L2.875 11.5L9.10417 9.10417L11.5 2.875Z" />
    </svg>
  )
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
