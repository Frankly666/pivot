/* SA-44 · Global Super Agent dispatch / conversation — RIGHT drawer only.
 *
 * IA: no selection → this right drawer is the global Super Agent surface;
 * a selected task → the existing MissionTaskModal peek (see MissionControlStage).
 * Left Multica Work tree is a reserved tab shell with NO conversation input.
 *
 * Multica sources for this surface:
 *   packages/views/issues/components/issue-peek.tsx (floating side peek shell,
 *     IssuePeekNav h-12 breadcrumb, trailing actions, close)
 *   apps/web/features/landing/site/demo/hero-board.tsx (IssuePeek header/footer)
 *   packages/views/chat/components/chat-input.tsx (chat composer shape: editor
 *     area px-3 py-2, ComposerToolbar, SubmitButton)
 *   packages/views/issues/components/comment-input.tsx + composer-frame.tsx
 *     (data-mc="comment-composer", rounded-lg bg-card ring-1, toolbar h-9)
 *   packages/views/issues/components/composer-focus.ts (registerComposerFocus:
 *     "The mounted comment composers, by issue, so a shortcut can reach the one
 *      for the issue in front of the user. The newest mount answers")
 *   packages/views/issues/hooks/use-issue-timeline.ts (issueTimelineOptions)
 *   packages/core/types/activity.ts (timeline rows for the mock turn thread)
 *
 * Kernel hooks: MissionComposer (dispatchRail) → dispatch.sendMessage,
 * ConsoleState.messages (MessageDto → messageToFeedEntry), activeTurnId /
 * lastTurnStatus, seedText from notes → composer path. The turn thread can stay
 * mock / existing events; MulticaActivityFeed is the full display port.
 */
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { ChevronRight, Folder, MoreHorizontal, X } from 'lucide-react'
import type { MessageSubmissionDto, WorkItemDto } from '../../contracts/api'
import type { ConsoleState } from '../../lib/store'
import { MulticaActivityFeed, FeedWorkingChip } from './MulticaActivityFeed'
import { FEED_ACTORS, buildFeed, messageToFeedEntry, type FeedEntry } from './activityFeedAdapter'

export interface GlobalSuperAgentDrawerProps {
  readonly state: ConsoleState
  readonly onSend: (submission: MessageSubmissionDto) => Promise<unknown>
  readonly onClose: () => void
  readonly onConfigureModel?: () => void
  /** MissionComposer with dispatchRail — the same kernel composer, moved right. */
  readonly composer: ReactNode
}

/** A Multica-shaped comment thread from kernel messages (display-only adapter). */
export function globalFeed(state: ConsoleState, items: readonly WorkItemDto[] = []): readonly FeedEntry[] {
  void items
  return buildFeed(state.messages.map(messageToFeedEntry), true)
}

export function GlobalSuperAgentDrawer({ state, onSend, onClose, onConfigureModel, composer }: GlobalSuperAgentDrawerProps) {
  const [localTurns, setLocalTurns] = useState<readonly FeedEntry[]>([])
  const turnSeq = useRef(0)
  const turns = useMemo(() => [...state.messages.map(messageToFeedEntry), ...localTurns], [state.messages, localTurns])
  const feed = useMemo(() => buildFeed(turns, true), [turns])

  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented) onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  const submit = (text: string) => {
    const stamp = new Date().toISOString()
    turnSeq.current += 1
    const id = `sa-drawer-${turnSeq.current}`
    setLocalTurns((current) => [...current, {
      type: 'comment', id, actor_type: 'member', actor_id: 'user:primary', actor_name: '胥帅',
      created_at: stamp, content: text, comment_type: 'comment',
      actor: { type: 'member', id: 'user:primary', name: '胥帅', initials: 'MC' },
    }])
    // Kernel hook: the global Super Agent turn goes through dispatch.sendMessage
    // via the same createSubmission contract as MissionComposer.
    void onSend({ client_message_id: `sa44-${Date.now()}`, text, task_ref: null, attachments: [] }).catch(() => undefined)
  }

  return (
    <aside className="mc-feed-drawer mc-sa-drawer" data-mc="global-super-agent-drawer" data-right-drawer="global" role="dialog" aria-modal="false" aria-label="Super Agent 全局对话">
      {/* issue-peek.tsx IssuePeekNav / hero-board.tsx IssuePeek header. */}
      <header className="mc-feed-drawer__header">
        <span className="mc-feed-drawer__crumb">
          <span className="mc-feed-drawer__project"><Folder size={14} className="size-3.5 shrink-0" aria-hidden="true" /><span>Super Agent</span></span>
          <ChevronRight size={12} className="size-3 shrink-0 text-faint-foreground" aria-hidden="true" />
          <span className="mc-feed-drawer__leaf">全局对话</span>
        </span>
        <span className="mc-feed-drawer__tools">
          <FeedWorkingChip actor={FEED_ACTORS.TRIAGE} />
          <button type="button" className="mc-feed-drawer__icon" aria-label="更多操作" title="更多操作" onClick={onConfigureModel}><MoreHorizontal size={16} /></button>
          <button type="button" className="mc-feed-drawer__icon" aria-label="关闭" title="关闭 (Esc)" onClick={onClose}><X size={16} /></button>
        </span>
      </header>
      <div className="mc-sa-drawer__body">
        <div className="mc-sa-drawer__head">
          <h2 className="mc-feed-drawer__title">Super Agent 全局派发</h2>
          <p className="mc-sa-drawer__subtitle">在这里向主脑下发指令或提问；点看板卡片时，任务对话会在同一个右侧抽屉里打开。</p>
        </div>
        {/* Full Multica activity display shell — feed is mock / existing kernel events for now. */}
        <MulticaActivityFeed entries={feed} onComment={submit} />
      </div>
      {/* chat-input.tsx / comment-input.tsx: the one global conversation input, right drawer. */}
      <div className="mc-sa-drawer__composer" data-right-composer="global">{composer}</div>
    </aside>
  )
}
