/* SA-44 REWORK · Global Super Agent dispatch / conversation — RIGHT drawer only.
 *
 * The right surface is Multica's issue-peek floating shell (donor classNames):
 *   `right-2 top-2 w-[min(var(--issue-peek-width),calc(100%-1rem))]
 *    rounded-xl bg-background shadow-[var(--floating-shadow)] ring-1
 *    ring-floating-border above-chat-launcher` (issue-peek.tsx:346)
 *   `flex h-12 shrink-0 items-center gap-2 border-b pr-2 pl-4 text-body`
 *   (hero-board.tsx IssuePeek header, mock-kit.tsx BreadcrumbHeader)
 * The activity column is the vendored Multica port with ONE sticky
 * `comment-composer` bottom input wired to the kernel submit adapter.
 *
 * Sources: packages/views/issues/components/issue-peek.tsx,
 * apps/web/features/landing/site/demo/{hero-board,mock-kit}.tsx,
 * packages/views/issues/components/issue-detail.tsx (sticky composer),
 * packages/views/issues/components/composer-frame.tsx (QUIET_SEND_CLASS),
 * packages/views/issues/components/composer-focus.ts (focus registry).
 */
import { useCallback, useEffect, useMemo, useRef } from 'react'
import { ChevronRight, Folder, MoreHorizontal, X } from 'lucide-react'
import { cn } from '../../vendor/multica/components/cn'
import { McIconButton } from '../../ui/multica-primitives'
import type { MessageSubmissionDto, WorkItemDto } from '../../contracts/api'
import type { ConsoleState } from '../../lib/store'
import { MulticaActivityFeed } from './MulticaActivityFeed'
import { composerFocusFor } from '../../vendor/multica/product/composer-focus'
import { buildFeed, messageTaskRef, messageToFeedEntry, type FeedEntry } from './activityFeedAdapter'
import { requestGlobalDispatch, subscribeGlobalDispatch, subscribeGlobalSeed, takeGlobalSeed } from './globalDispatch'
import { uid } from '../../lib/ids'

export interface GlobalSuperAgentDrawerProps {
  readonly state: ConsoleState
  readonly onSend: (submission: MessageSubmissionDto) => Promise<unknown>
  readonly onClose: () => void
  readonly onConfigureModel?: () => void
}

/** Turn-scoped kernel messages (M4 / "dedup global drawer error-wall").
 * The shipped kernel snapshot repeats one gateway error N times; group by
 * turn_id + text + role so the conversation reads as a thread, and cap the
 * visible wall at the newest turn's messages. */
export function globalFeed(state: ConsoleState, items: readonly WorkItemDto[] = []): readonly FeedEntry[] {
  void items
  // W-A06: the global drawer shows ONLY kernel `store.messages` with
  // task_ref: null. KERNEL ONLY — no MULTICA_TRIAGE_FEED prepend.
  const messages = state.messages.filter((message) => messageTaskRef(message) === null)
  const turns = messages.map((m) => m.turn_id ?? m.client_message_id)
  const newestTurn = turns.length ? turns[turns.length - 1] : null
  const scoped = newestTurn ? messages.filter((m) => (m.turn_id ?? m.client_message_id) === newestTurn) : messages
  const seen = new Set<string>()
  const deduped = scoped.filter((m) => {
    const key = `${m.role}|${m.text}|${m.status}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
  return buildFeed(deduped.map(messageToFeedEntry), false)
}

export function GlobalSuperAgentDrawer({ state, onSend, onClose, onConfigureModel }: GlobalSuperAgentDrawerProps) {
  const feed = useMemo(() => globalFeed(state), [state.messages])
  const rootRef = useRef<HTMLElement>(null)
  /* SA-84 #2: the rail input's text lands in this drawer's donor composer. The vendored
   * ContentEditor is an uncontrolled textarea, so the value goes through the native value setter
   * plus an `input` event — the donor's own onUpdate → draft store path then owns it. */
  const applySeed = useCallback((text: string) => {
    const input = rootRef.current?.querySelector<HTMLTextAreaElement>('[data-mc="comment-composer-input"]')
    if (!input) return
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set?.call(input, text)
    input.dispatchEvent(new Event('input', { bubbles: true }))
    input.focus()
  }, [])
  useEffect(() => subscribeGlobalSeed(applySeed), [applySeed])
  useEffect(() => { const seed = takeGlobalSeed(); if (seed) applySeed(seed) }, [applySeed])
  // composer-focus.ts: the mounted composer for "global" owns the focus path;
  // requestGlobalDispatch queues focus when the composer isn't mounted yet.
  useEffect(() => subscribeGlobalDispatch(() => { const focus = composerFocusFor('global'); if (focus) focus() }), [])

  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented) onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  /** W-A06: ONE kernel submit adapter — Multica's Leave-a-comment →
   * dispatch.sendMessage with `task_ref: null` (global Super Agent turn). */
  const submit = async (text: string) => {
    await onSend({ client_message_id: `sa62-${uid('msg')}`, text, task_ref: null, attachments: [] })
  }

  return (
    <aside className={cn(
      'absolute z-30 flex flex-col right-2 top-2 bottom-2 w-[min(var(--issue-peek-width),calc(100%-1rem))] overflow-hidden',
      'rounded-xl bg-background shadow-[var(--floating-shadow)] ring-1 ring-floating-border above-chat-launcher',
    )} data-mc="global-super-agent-drawer" data-right-drawer="global" ref={rootRef} role="dialog" aria-modal="false" aria-label="Super Agent 全局对话">
      {/* hero-board.tsx IssuePeek header / mock-kit.tsx BreadcrumbHeader. */}
      <div className="flex h-12 shrink-0 items-center gap-2 border-b border-border pr-2 pl-4 text-body">
        <span className="flex min-w-0 flex-1 items-center gap-1.5 overflow-hidden">
          <span className="flex min-w-0 items-center gap-1 text-muted-foreground">
            <Folder className="size-3.5 shrink-0" aria-hidden="true" />
            <span className="truncate">Super Agent</span>
          </span>
          <ChevronRight className="size-3 shrink-0 text-faint-foreground" aria-hidden="true" />
          <span className="shrink-0 font-medium">全局对话</span>
        </span>
        <span className="flex shrink-0 items-center gap-1">
          <button type="button" aria-label="更多操作" title="更多操作" onClick={onConfigureModel} className="inline-flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground"><MoreHorizontal size={16} /></button>
          <button type="button" aria-label="关闭" title="关闭 (Esc)" onClick={onClose} className="inline-flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground"><X size={16} /></button>
          {/* Step 2: the demo mock-kit HeaderButton tree-shake guard is replaced
              by the product icon-button port (packages/ui/components/common/
              icon-button.tsx → ui/multica-primitives.tsx McIconButton). */}
          <span hidden><McIconButton label="更多操作"><MoreHorizontal className="size-4.5" /></McIconButton></span>
        </span>
      </div>
      {/* W-A06: ONE kernel-only Multica activity surface (store.messages with
          task_ref:null). Demo story/gallery/PR fixture stay off this path. */}
      {/* SA-84 #1: the feed column fills the drawer; its sticky composer is pushed to the
          bottom by [data-right-drawer="global"] CSS in styles/multica-shell.css. */}
      <div className="flex flex-1 min-h-0 flex-col" data-sa84-drawer-feed="">
        <MulticaActivityFeed entries={feed} onSubmit={submit} issueId="global" kernel />
      </div>
    </aside>
  )
}

/** Re-export the focus request so the rail/header New path stays a single call. */
export { requestGlobalDispatch }
