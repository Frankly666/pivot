import type { ReactNode } from 'react'
import { statusCategoryOfKey } from '../stubs/core/issues/index'
import { isBuiltInIssueStatus } from '../stubs/core/issue-statuses/index'
import type {
  BuiltInIssueStatus,
  IssueStatus,
  IssueStatusCategory,
  IssueStatusIcon,
} from '../stubs/core/types'
import { STATUS_CONFIG } from '../stubs/core/issues/config'
import { paletteColor, paletteSlot } from '../stubs/core/appearance'

// Geometry constants (viewBox 0 0 14 14, center 7,7) — Multica status-icon.tsx

const CX = 7
const CY = 7
const OUTER_R = 6
const FILL_R = 3.5

function piePath(cx: number, cy: number, r: number, progress: number): string {
  const angle = 2 * Math.PI * progress
  const endX = cx + r * Math.sin(angle)
  const endY = cy - r * Math.cos(angle)
  const largeArc = progress > 0.5 ? 1 : 0
  return `M${cx},${cy} L${cx},${cy - r} A${r},${r} 0 ${largeArc},1 ${endX},${endY} Z`
}

function ProgressCircle({ progress, children }: { progress: number; children?: ReactNode }) {
  return (
    <>
      <circle cx={CX} cy={CY} r={OUTER_R} fill="none" stroke="currentColor" strokeWidth={1.5} strokeDasharray="3.14 0" strokeDashoffset={-0.7} />
      {progress > 0 ? <path d={piePath(CX, CY, FILL_R, progress)} fill="currentColor" /> : null}
      {children}
    </>
  )
}

function DottedRing() {
  return (
    <>
      {Array.from({ length: 16 }, (_, i) => {
        const angle = (i / 16) * Math.PI * 2 - Math.PI / 2
        return <circle key={i} cx={CX + OUTER_R * Math.cos(angle)} cy={CY + OUTER_R * Math.sin(angle)} r={0.55} fill="currentColor" />
      })}
    </>
  )
}

function BacklogIcon() { return <DottedRing /> }
function TodoIcon() { return <ProgressCircle progress={0} /> }
function InProgressIcon() { return <ProgressCircle progress={0.5} /> }
function InReviewIcon() { return <ProgressCircle progress={0.75} /> }
function DoneIcon() {
  return (
    <>
      <circle cx={CX} cy={CY} r={OUTER_R} fill="currentColor" />
      <path d="M10.951 4.24896C11.283 4.58091 11.283 5.11909 10.951 5.45104L5.95104 10.451C5.61909 10.783 5.0809 10.783 4.74896 10.451L2.74896 8.45104C2.41701 8.11909 2.41701 7.5809 2.74896 7.24896C3.0809 6.91701 3.61909 6.91701 3.95104 7.24896L5.35 8.64792L9.74896 4.24896C10.0809 3.91701 10.6191 3.91701 10.951 4.24896Z" fill="white" stroke="none" />
    </>
  )
}
function BlockedIcon() {
  return (
    <>
      <circle cx={CX} cy={CY} r={OUTER_R} fill="none" stroke="currentColor" strokeWidth={1.5} />
      <path d="M3.5 3.5 L10.5 10.5" stroke="currentColor" strokeWidth={1.5} strokeLinecap="round" />
    </>
  )
}
function CancelledIcon() {
  return (
    <>
      <circle cx={CX} cy={CY} r={OUTER_R} fill="none" stroke="currentColor" strokeWidth={1.5} />
      <path d="M4.5 4.5 L9.5 9.5 M9.5 4.5 L4.5 9.5" stroke="currentColor" strokeWidth={1.5} strokeLinecap="round" />
    </>
  )
}

const STATUS_RENDERERS: Record<BuiltInIssueStatus, () => ReactNode> = {
  backlog: BacklogIcon, todo: TodoIcon, in_progress: InProgressIcon, in_review: InReviewIcon,
  done: DoneIcon, blocked: BlockedIcon, cancelled: CancelledIcon,
}
const CATEGORY_RENDERER: Record<IssueStatusCategory, BuiltInIssueStatus> = {
  unstarted: 'todo', started: 'in_progress', done: 'done', closed: 'cancelled',
}
const ICON_RENDERERS: Record<IssueStatusIcon, () => ReactNode> = {
  dotted: BacklogIcon, circle: TodoIcon, half: InProgressIcon, three_quarters: InReviewIcon,
  check: DoneIcon, slash: BlockedIcon, cross: CancelledIcon,
}
const BUILT_IN_ICON_COLOR: Record<BuiltInIssueStatus, string> = {
  backlog: 'text-status-backlog', todo: 'text-status-todo', in_progress: 'text-status-in-progress',
  in_review: 'text-status-in-review', done: 'text-status-done', blocked: 'text-status-blocked',
  cancelled: 'text-status-cancelled',
}

/** Multica packages/views/issues/components/status-icon.tsx — public StatusIcon. */
export function StatusIcon({
  status, category: categoryProp, color, icon, className = 'h-4 w-4', inheritColor = false,
}: {
  status: IssueStatus | string
  category?: IssueStatusCategory
  color?: string | null
  icon?: string | null
  className?: string
  inheritColor?: boolean
}) {
  const category = categoryProp ?? statusCategoryOfKey(status)
  const builtIn = isBuiltInIssueStatus(status) ? status : null
  const customRenderer = icon && Object.hasOwn(ICON_RENDERERS, icon) ? ICON_RENDERERS[icon as IssueStatusIcon] : null
  const Renderer = (builtIn ? STATUS_RENDERERS[builtIn] : customRenderer)
    ?? STATUS_RENDERERS[CATEGORY_RENDERER[category]] ?? TodoIcon
  const useCustomColor = !builtIn && !inheritColor && Boolean(color)
  const customColor = !builtIn && color ? color : undefined

  return (
    <svg
      data-mc="status-icon"
      data-color={customColor}
      data-palette={customColor ? (paletteSlot(customColor) ?? undefined) : undefined}
      viewBox="0 0 14 14"
      fill="none"
      style={useCustomColor ? { color: paletteColor(color) } : undefined}
      className={`${className} ${
        inheritColor || useCustomColor
          ? ''
          : builtIn
            ? BUILT_IN_ICON_COLOR[builtIn]
            : STATUS_CONFIG[category]?.iconColor ?? 'text-muted-foreground'
      } shrink-0`}
    >
      <Renderer />
    </svg>
  )
}
