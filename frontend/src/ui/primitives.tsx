/** Minimal UI primitives: buttons, icons, modals (zero business terms). */

import type { ButtonHTMLAttributes, ReactNode } from 'react'
import {
  Archive,
  ArrowUp,
  Check,
  Pause,
  Play,
  Search,
  Settings,
  X,
} from 'lucide-react'

export function PivotMark() {
  return (
    <svg viewBox="0 0 24 24" width={16} height={16} fill="currentColor" aria-hidden="true">
      <polygon points="5.2,20.5 5.2,6.4 9.5,3.5 9.5,17.6" />
      <polygon points="11.2,3.5 19.5,3.5 19.5,12 15.6,14.6 15.6,7.7 11.2,7.7" />
      <polygon points="11.2,9.6 14.2,9.6 14.2,14.8 11.2,16.8" fillOpacity="0.48" />
    </svg>
  )
}

export const SearchGlyph = () => <Search size={13} aria-hidden="true" />
export const SendGlyph = () => <ArrowUp size={15} aria-hidden="true" />
export const SettingsGlyph = () => <Settings size={14} aria-hidden="true" />
export const CloseGlyph = () => <X size={14} aria-hidden="true" />
export const CheckGlyph = () => <Check size={12} aria-hidden="true" />
export const PauseGlyph = () => <Pause size={12} aria-hidden="true" />
export const PlayGlyph = () => <Play size={12} aria-hidden="true" />
export const ArchiveGlyph = () => <Archive size={12} aria-hidden="true" />

export function Button({
  tone = 'default',
  className = '',
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  tone?: 'default' | 'primary' | 'warning'
  children: ReactNode
}) {
  const toneCls = tone === 'primary' ? 'is-primary' : tone === 'warning' ? 'is-warning' : ''
  return (
    <button type="button" className={`pivot-btn ${toneCls} ${className}`.trim()} {...rest}>
      {children}
    </button>
  )
}

export function Modal({
  title,
  onClose,
  children,
}: {
  title: string
  onClose: () => void
  children: ReactNode
}) {
  return (
    <div className="pivot-modal-backdrop" onClick={onClose}>
      <div className="pivot-modal" role="dialog" aria-label={title} onClick={(e) => e.stopPropagation()}>
        <div className="mission-col__head">
          <strong>{title}</strong>
          <Button onClick={onClose} aria-label="关闭">
            <CloseGlyph />
          </Button>
        </div>
        {children}
      </div>
    </div>
  )
}
