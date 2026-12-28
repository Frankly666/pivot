import type { ReactNode } from 'react'
import { SuperAgentMark } from './PivotBrandMarks'
import { useDelayedLoading } from './waitingMotion'

export type SurfacePlaceholderVariant =
  | 'board'
  | 'list'
  | 'chat'
  | 'settings'
  | 'settings-pane'
  | 'embed'
  | 'compact'
  | 'inline'
  | 'pill'

const VARIANT_CLASS: Readonly<Record<SurfacePlaceholderVariant, string>> = {
  board: 'p2-skel--board',
  list: 'p2-skel--list',
  chat: 'p2-skel--chat',
  settings: 'p2-skel--settings',
  'settings-pane': 'p2-skel--settings-pane',
  embed: 'p2-skel--embed',
  compact: 'p2-skel--compact',
  inline: 'p2-skel--inline',
  pill: 'p2-skel--pill',
}

const LIST_ROWS = [
  { title: '34%', sub: '56%', tag: '56px' },
  { title: '24%', sub: '42%', tag: '44px' },
  { title: '30%', sub: '62%', tag: '60px' },
  { title: '22%', sub: '48%', tag: '48px' },
  { title: '28%', sub: '52%', tag: '52px' },
] as const

const BOARD_COLS = [
  { head: '42%', cards: ['88%', '70%', '82%'] },
  { head: '36%', cards: ['76%', '90%'] },
  { head: '40%', cards: ['84%', '64%', '74%'] },
] as const

function MiniMark() {
  return <SuperAgentMark size={14} strokeWidth={2.1} className="p2-skel__mark" />
}

function Bar({ className = '', width, height }: { readonly className?: string; readonly width?: string; readonly height?: string }) {
  return <span className={`p2-skel__bar craft-skeleton-row${className ? ` ${className}` : ''}`} style={width || height ? { width, height } : undefined} aria-hidden="true" />
}

function SkeletonRows({ rows = LIST_ROWS, compact = false }: { readonly rows?: readonly { readonly title: string; readonly sub: string; readonly tag: string }[]; readonly compact?: boolean }) {
  return (
    <div className={`p2-skel__rows${compact ? ' is-compact' : ''}`} aria-hidden="true">
      {rows.map((row, index) => (
        <div className="p2-skel__row" key={index} style={{ animationDelay: `${index * 40}ms` }}>
          <span className="p2-skel__bar p2-skel__row-icon" />
          <div className="p2-skel__row-body">
            <Bar className="p2-skel__line" width={row.title} height="12px" />
            <Bar className="p2-skel__line is-muted" width={row.sub} height="8px" />
          </div>
          <Bar className="p2-skel__row-tag" width={row.tag} height="22px" />
        </div>
      ))}
    </div>
  )
}

function StatusChip({ label, subtle = false }: { readonly label: ReactNode; readonly subtle?: boolean }) {
  return (
    <div className={`p2-skel__status${subtle ? ' is-subtle' : ''}`}>
      <MiniMark />
      <span className="p2-skel__spinner" aria-hidden="true" />
      <span className="p2-skel__label">{label}</span>
    </div>
  )
}

export interface SurfacePlaceholderProps {
  readonly variant?: SurfacePlaceholderVariant
  readonly label: string
  readonly detail?: string
  readonly immediate?: boolean
  readonly compact?: boolean
  readonly overlay?: boolean
  readonly className?: string
}

export function SurfacePlaceholder({
  variant = 'list',
  label,
  detail,
  immediate = false,
  compact = false,
  overlay = false,
  className = '',
}: SurfacePlaceholderProps) {
  // Episode 017 · 300ms delay threshold / 500ms min hold (immediate or test mode renders straightaway)
  const delayedVisible = useDelayedLoading(true, 300, 500)
  const readyToShow = immediate || import.meta.env.MODE === 'test' || delayedVisible
  if (!readyToShow) return null
  const classes = [
    'p2-skel',
    VARIANT_CLASS[variant],
    immediate ? 'p2-skel--immediate' : 'p2-skel--delayed',
    compact ? 'p2-skel--compact' : '',
    overlay ? 'p2-skel--overlay' : '',
    className,
  ].filter(Boolean).join(' ')

  if (variant === 'inline') {
    return (
      <span className={classes} role="status" aria-live="polite" aria-busy="true">
        <Bar className="p2-skel__inline-bar" width="56px" height="16px" />
        <span className="p2-sr-only">{label}</span>
      </span>
    )
  }

  if (variant === 'pill') {
    return (
      <span className={classes} role="status" aria-live="polite" aria-busy="true">
        <span className="p2-skel__spinner" aria-hidden="true" />
        <span>{label}</span>
      </span>
    )
  }

  return (
    <div className={classes} role="status" aria-live="polite" aria-busy="true" data-surface-placeholder={variant}>
      {variant === 'board' && (
        <div className="p2-skel__board" aria-hidden="true">
          <div className="p2-skel__topbar">
            <Bar width="108px" height="20px" />
            <Bar width="64px" height="20px" />
            <span className="p2-skel__spacer" />
            <Bar width="78px" height="28px" className="is-pill" />
          </div>
          <div className="p2-skel__cols">
            {BOARD_COLS.map((col, colIndex) => (
              <div className="p2-skel__col" key={colIndex}>
                <Bar width={col.head} height="13px" />
                {col.cards.map((width, cardIndex) => (
                  <div className="p2-skel__card" key={cardIndex}>
                    <Bar width={width} height="13px" />
                    <Bar width={cardIndex % 2 === 0 ? '62%' : '48%'} height="9px" className="is-muted" />
                    <div className="p2-skel__card-foot">
                      <Bar width="42px" height="8px" className="is-muted" />
                      <Bar width="28px" height="8px" className="is-muted" />
                    </div>
                  </div>
                ))}
              </div>
            ))}
          </div>
        </div>
      )}

      {variant === 'list' && (
        <div className="p2-skel__frame" aria-hidden="true">
          <div className="p2-skel__header">
            <span className="p2-skel__bar p2-skel__hero-icon" />
            <div className="p2-skel__header-text">
              <Bar width="132px" height="20px" />
              <Bar width="260px" height="10px" className="is-muted" />
            </div>
            <span className="p2-skel__spacer" />
            <Bar width="84px" height="32px" className="is-pill" />
          </div>
          <div className="p2-skel__toolbar">
            <Bar width="210px" height="32px" className="is-pill" />
            <Bar width="160px" height="32px" className="is-pill" />
          </div>
          <SkeletonRows />
        </div>
      )}

      {variant === 'chat' && (
        <div className="p2-skel__chat" aria-hidden="true">
          {!compact && (
            <div className="p2-skel__topbar">
              <Bar width="96px" height="18px" />
              <span className="p2-skel__spacer" />
              <Bar width="28px" height="28px" className="is-pill" />
            </div>
          )}
          <div className="p2-skel__messages">
            <div className="p2-skel__bubble is-user">
              <Bar width="180px" height="11px" />
            </div>
            <div className="p2-skel__bubble is-assistant">
              <Bar width="78%" height="11px" />
              <Bar width="64%" height="11px" className="is-muted" />
              <Bar width="42%" height="11px" className="is-muted" />
            </div>
            {!compact && (
              <div className="p2-skel__bubble is-user">
                <Bar width="136px" height="11px" />
              </div>
            )}
          </div>
          <div className="p2-skel__composer">
            <Bar width="44%" height="12px" className="is-muted" />
            <div className="p2-skel__composer-foot">
              <Bar width="28px" height="22px" className="is-pill" />
              <Bar width="64px" height="22px" className="is-pill" />
              <span className="p2-skel__spacer" />
              <Bar width="28px" height="28px" className="is-circle" />
            </div>
          </div>
        </div>
      )}

      {variant === 'settings' && (
        <div className="p2-skel__settings" aria-hidden="true">
          <aside className="p2-skel__settings-nav">
            <Bar width="58px" height="16px" />
            {['72%', '64%', '78%', '56%', '68%'].map((width, index) => (
              <Bar key={index} width={width} height="30px" className="is-pill" />
            ))}
          </aside>
          <div className="p2-skel__settings-body">
            <Bar width="136px" height="22px" />
            <Bar width="248px" height="11px" className="is-muted" />
            <div className="p2-skel__settings-group">
              <SkeletonRows rows={LIST_ROWS.slice(0, 4)} compact />
            </div>
          </div>
        </div>
      )}

      {variant === 'settings-pane' && (
        <div className="p2-skel__settings-pane" aria-hidden="true">
          <div className="p2-skel__settings-group">
            <SkeletonRows rows={LIST_ROWS.slice(0, 4)} compact />
          </div>
        </div>
      )}

      {variant === 'embed' && (
        <div className="p2-skel__frame p2-skel__embed" aria-hidden="true">
          <div className="p2-skel__topbar">
            <span className="p2-skel__bar p2-skel__row-icon" />
            <Bar width="124px" height="18px" />
            <span className="p2-skel__spacer" />
            <Bar width="72px" height="28px" className="is-pill" />
            <Bar width="84px" height="28px" className="is-pill" />
          </div>
          <div className="p2-skel__kpis">
            {[0, 1, 2].map((index) => (
              <div className="p2-skel__kpi" key={index}>
                <Bar width="42%" height="9px" className="is-muted" />
                <Bar width="58%" height="18px" />
              </div>
            ))}
          </div>
          <SkeletonRows />
        </div>
      )}

      {variant === 'compact' && (
        <div className="p2-skel__compact-lines" aria-hidden="true">
          <Bar width="64%" height="11px" />
          <Bar width="88%" height="9px" className="is-muted" />
          <Bar width="48%" height="9px" className="is-muted" />
        </div>
      )}

      <StatusChip label={detail ? `${label} · ${detail}` : label} subtle={variant === 'compact'} />
    </div>
  )
}
