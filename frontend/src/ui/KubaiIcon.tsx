import { forwardRef, useSyncExternalStore, type ComponentPropsWithRef } from 'react'
import type { KubaiIconComponent } from 'kubai-icons-react/line'
import type { LucideIcon, LucideProps } from 'lucide-react'
import './kubai-icons.css'

// Share one media listener and one root observer across the rail and all cards.
const media = typeof window === 'undefined' ? undefined : window.matchMedia?.('(prefers-reduced-motion: reduce)')
const listeners = new Set<() => void>()
let observer: MutationObserver | undefined

function refresh() {
  listeners.forEach(listener => listener())
}

function subscribe(listener: () => void) {
  if (!listeners.size) {
    media?.addEventListener?.('change', refresh)
    if (typeof MutationObserver !== 'undefined') {
      observer = new MutationObserver(refresh)
      observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-reduced-motion'] })
    }
  }
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
    if (!listeners.size) {
      media?.removeEventListener?.('change', refresh)
      observer?.disconnect()
      observer = undefined
    }
  }
}

function motionDisabled() {
  // Kubai's parent trigger requires closest(), absent in lightweight DOM renderers.
  return typeof document === 'undefined' || !document.documentElement?.closest
    || document.documentElement.dataset.reducedMotion === 'true' || !!media?.matches
}

type Props = Omit<ComponentPropsWithRef<KubaiIconComponent>, 'hover' | 'trigger'> & { icon: KubaiIconComponent }

export function KubaiIcon({ icon: Icon, color = 'currentColor', ...props }: Props) {
  const still = useSyncExternalStore(subscribe, motionDisabled, () => true)
  const trigger = still ? 'none' : 'parent'
  // Kubai mutates SVG layers on animation frames. Remount to restore the original
  // paths even when the user switches off motion partway through a hover.
  return <Icon key={trigger} data-kubai-icon="" trigger={trigger} color={color} {...props} />
}

export function lineIcon(Icon: KubaiIconComponent, baseClass = ''): LucideIcon {
  const Glyph = forwardRef<SVGSVGElement, LucideProps>(function Glyph({
    size = 24, strokeWidth = 1.65, className, absoluteStrokeWidth, nonScalingStroke, ...props
  }, ref) {
    const scale = (absoluteStrokeWidth || nonScalingStroke) && Number(size) ? 24 / Number(size) : 1
    return <KubaiIcon icon={Icon} ref={ref} variant="outline" size={size} strokeWidth={Number(strokeWidth) * scale}
      className={[baseClass, className].filter(Boolean).join(' ')} {...props} />
  })
  Glyph.displayName = Icon.displayName
  return Glyph
}
