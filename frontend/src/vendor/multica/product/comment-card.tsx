/** Mountable CommentCard shell from Multica comment-card.tsx.
 * Preserves data-mc="comment", data-comment-header/content/actions, Card overflow-clip,
 * rounded-xl border, actor row + body. Runtime hooks stubbed; visual tree is Multica's. */
import type { ReactNode } from 'react'
import { Card } from '../stubs/ui/components/ui/card'
import { cn } from '../components/cn'
import { ActorAvatar } from '../components/actor-avatar'
import { CornerUpLeft, MoreHorizontal, SmilePlus } from 'lucide-react'

export interface CommentCardMountProps {
  id: string
  actorType: string
  actorId: string
  actorName: string
  actorInitials?: string
  timeLabel: string
  content?: ReactNode
  reply?: boolean
  actions?: boolean
  className?: string
}

export function CommentCard({
  id,
  actorType,
  actorId,
  actorName,
  actorInitials,
  timeLabel,
  content,
  reply = false,
  actions = true,
  className,
}: CommentCardMountProps) {
  const initials = actorInitials ?? actorName.slice(0, 2)
  return (
    <Card
      data-mc="comment"
      data-author-type={actorType}
      data-actor-id={actorId}
      className={cn('!py-0 !gap-0 overflow-clip transition-colors duration-700', reply && 'border-t border-border/50 rounded-none', className)}
    >
      <div data-comment-block className="transition-colors duration-700">
        <div className={cn('px-4 max-md:px-3', reply ? 'py-1.5' : 'pt-3 pb-2')}>
          <div className="flex items-center gap-2.5" data-comment-header>
            <ActorAvatar name={actorName} initials={initials} size="md" />
            <span className="shrink-0 cursor-pointer text-body font-medium">{actorName}</span>
            <span className="shrink-0 text-label text-muted-foreground cursor-default">{timeLabel}</span>
            {actions ? (
              <div data-comment-actions className="ml-auto flex shrink-0 items-center gap-0.5">
                <button type="button" aria-label="回复" className="inline-flex size-6 items-center justify-center rounded-md text-muted-foreground hover:bg-muted">
                  <CornerUpLeft className="size-3.5" />
                </button>
                <button type="button" aria-label="表情" className="inline-flex size-6 items-center justify-center rounded-md text-muted-foreground hover:bg-muted">
                  <SmilePlus className="size-3.5" />
                </button>
                <button type="button" aria-label="更多" className="inline-flex size-6 items-center justify-center rounded-md text-muted-foreground hover:bg-muted">
                  <MoreHorizontal className="size-3.5" />
                </button>
              </div>
            ) : null}
          </div>
        </div>
        <div className="px-4 max-md:px-3 pb-3 text-body leading-relaxed text-foreground" data-comment-content={id}>
          {content}
        </div>
      </div>
    </Card>
  )
}

/** Reply row under a comment — Multica data-mc="comment-reply". */
export function CommentReply({
  id,
  actorName,
  actorInitials,
  timeLabel,
  content,
}: {
  id: string
  actorName: string
  actorInitials?: string
  timeLabel: string
  content: ReactNode
}) {
  return (
    <div data-mc="comment-reply" className="border-t border-border/50 bg-muted/20 px-4 max-md:px-3 py-2">
      <div className="flex items-center gap-2">
        <ActorAvatar name={actorName} initials={actorInitials ?? actorName.slice(0, 2)} size="sm" />
        <span className="text-caption font-medium">{actorName}</span>
        <span className="text-micro text-muted-foreground">{timeLabel}</span>
      </div>
      <div className="mt-1 pl-7 text-caption leading-relaxed" data-comment-content={id}>{content}</div>
    </div>
  )
}
