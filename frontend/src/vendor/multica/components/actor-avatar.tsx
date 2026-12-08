/* Adapted from /workspace/multica packages/ui/components/common/actor-avatar.tsx.
 * Keeps the donor's data-slot / data-mc / data-type attributes and the
 * `inline-flex shrink-0 items-center justify-center font-medium overflow-hidden`
 * + `bg-muted text-muted-foreground rounded-avatar` class strings; the
 * --avatar-slot-size / scaled() geometry is verbatim. Only imports and the
 * emoji/MulticaIcon branches (which need core packages) are removed. */
import { cn } from './cn'

const AVATAR_SIZE_PX: Record<string, number> = { xs: 16, sm: 20, md: 24 }
const DEFAULT_AVATAR_SIZE = 'md'

export function ActorAvatar({ name, initials, size = DEFAULT_AVATAR_SIZE, className, actorType, actorId, avatarUrl, profileRequiresDirectoryEntry, enableHoverCard, showStatusDot, ...rest }: {
  readonly name?: string
  readonly initials?: string
  readonly size?: string
  readonly className?: string
  readonly actorType?: string
  readonly actorId?: string
  readonly avatarUrl?: string | null
  readonly profileRequiresDirectoryEntry?: boolean
  readonly enableHoverCard?: boolean
  readonly showStatusDot?: boolean
  readonly [k: string]: unknown
}) {
  void [actorType, actorId, avatarUrl, profileRequiresDirectoryEntry, enableHoverCard, showStatusDot, rest]
  const safeName = name ?? String(actorId ?? "?")
  const safeInitials = initials ?? safeName.slice(0, 2)
  const diameter = `var(--avatar-slot-size, ${AVATAR_SIZE_PX[size]}px)`
  const scaled = (ratio: number) => `calc(${diameter} * ${ratio})`
  return (
    <div
      data-slot="avatar"
      data-mc="avatar"
      data-type="member"
      className={cn('inline-flex shrink-0 items-center justify-center font-medium overflow-hidden bg-muted text-muted-foreground', className, 'rounded-avatar')}
      style={{ width: diameter, height: diameter, fontSize: scaled(0.45) }}
    >
      <span className="select-none leading-none" aria-label={safeName}>{safeInitials}</span>
    </div>
  )
}
