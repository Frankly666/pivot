/* Adapted from /workspace/multica packages/ui/components/common/actor-avatar.tsx.
 * Keeps the donor's data-slot / data-mc / data-type attributes and the
 * `inline-flex shrink-0 items-center justify-center font-medium overflow-hidden`
 * + `bg-muted text-muted-foreground rounded-avatar` class strings; the
 * --avatar-slot-size / scaled() geometry is verbatim. Only imports and the
 * emoji/MulticaIcon branches (which need core packages) are removed.
 * Step3 cut3: the donor's isAgent branch is restored against the string
 * `actorType` this repo's callers pass. The donor Bot glyph
 * (packages/ui/icons/glyphs.ts) is inlined as <svg> with createIcon's defaults
 * (viewBox 0 0 24 24, strokeWidth 2, round caps/joins) because the local
 * @multica/ui/icons stub only re-exports lucide and has no Bot. */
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
  void [actorId, avatarUrl, profileRequiresDirectoryEntry, enableHoverCard, showStatusDot, rest]
  const isAgent = actorType === 'agent'
  const safeName = name ?? String(actorId ?? "?")
  /* Step3 dialog rework · initials fallback now matches the donor.
   *
   * Donor: packages/views/common/actor-avatar.tsx:117 passes
   *   initials={getActorInitials(actorType, actorId, resolvedName)}
   * and packages/core/workspace/hooks.ts:130-141 computes it as
   *   name.split(" ").map((w) => w[0]).join("").toUpperCase().slice(0, 2)
   * The donor UI avatar (packages/ui/components/common/actor-avatar.tsx:16)
   * takes `initials` as a REQUIRED prop and renders it as-is (:96) — it has no
   * fallback of its own. Pivot's callers pass no `initials`, so this port used
   * to fall back to `safeName.slice(0, 2)`, which is a DIFFERENT algorithm: a
   * two-character name with no space (「胥帅」) painted the whole name in the
   * avatar next to the full name again. The fallback is now the donor's own
   * computation (「胥帅」 → 「胥」); callers that pass `initials` are unchanged. */
  const safeInitials = initials ?? safeName.split(' ').map((w) => w[0]).join('').toUpperCase().slice(0, 2)
  const diameter = `var(--avatar-slot-size, ${AVATAR_SIZE_PX[size]}px)`
  const scaled = (ratio: number) => `calc(${diameter} * ${ratio})`
  return (
    <div
      data-slot="avatar"
      data-mc="avatar"
      data-type={isAgent ? 'agent' : 'member'}
      className={cn('inline-flex shrink-0 items-center justify-center font-medium overflow-hidden bg-muted text-muted-foreground', className, 'rounded-avatar')}
      style={{ width: diameter, height: diameter, fontSize: scaled(0.45) }}
    >
      {isAgent ? (
        <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" style={{ width: scaled(0.55), height: scaled(0.55) }}>
          <path d="M3.5 13.25 C3.5 10.25 3.5 9.01 4.38 8.13 C5.26 7.25 6.5 7.25 9.5 7.25 L14.5 7.25 C17.5 7.25 18.74 7.25 19.62 8.13 C20.5 9.01 20.5 10.25 20.5 13.25 L20.5 14.75 C20.5 17.75 20.5 18.99 19.62 19.87 C18.74 20.75 17.5 20.75 14.5 20.75 L9.5 20.75 C6.5 20.75 5.26 20.75 4.38 19.87 C3.5 18.99 3.5 17.75 3.5 14.75 Z" className="icon-body" />
          <path d="M12 7.25V4.5" />
          <circle fill="currentColor" stroke="none" cx="12" cy="3.25" r="1.35" />
          <path d="M9 12.75v2M15 12.75v2" className="icon-cut" />
          <path d="M1.75 12.75v3M22.25 12.75v3" />
        </svg>
      ) : (
        <span className="select-none leading-none" aria-label={safeName}>{safeInitials}</span>
      )}
    </div>
  )
}
