import { useDelayedLoading } from './waitingMotion'
import './craft-skeleton.css'

export type CraftSkeletonVariant = 'cards' | 'rows'

export function CraftSkeleton({
  loading,
  variant = 'cards',
  count = variant === 'cards' ? 6 : 5,
  className = '',
}: {
  loading: boolean
  variant?: CraftSkeletonVariant
  count?: number
  className?: string
}) {
  const visible = useDelayedLoading(loading, 300, 500)
  if (!visible) return null
  const items = Array.from({ length: Math.max(1, count) })
  return <div className={`craft-skeleton craft-skeleton--${variant} ${className}`.trim()} role="status" aria-label="正在加载" aria-live="polite">
    {items.map((_, index) => variant === 'cards'
      ? <article className="craft-skeleton__card" key={index} style={{ '--sk-index': index } as React.CSSProperties}>
        <span className="craft-skeleton__cover" />
        <span className="craft-skeleton__line craft-skeleton__line--title" />
        <span className="craft-skeleton__line craft-skeleton__line--meta" />
        <span className="craft-skeleton__line craft-skeleton__line--foot" />
      </article>
      : <div className="craft-skeleton__row" key={index} style={{ '--sk-index': index } as React.CSSProperties}>
        <span className="craft-skeleton__dot" />
        <span className="craft-skeleton__line craft-skeleton__line--row-title" />
        <span className="craft-skeleton__line craft-skeleton__line--row-meta" />
      </div>)}
  </div>
}
