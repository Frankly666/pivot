/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__MissionTaskModal.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:949 (data-act="cmd-task")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import type { CardAction, GateDto, MessageDto, MessageReceiptDto, MessageSubmissionDto, SettingsDto, TaskDetailDto, TaskEventDto, TaskPriority, WorkItemDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'
import type { ConsoleDispatch } from '../../registry/types'
import { accessLabel, gateLabel, STATE_LABELS } from '../../lib/labels'
import { Markdown } from '../../lib/markdown'
import { Terminal as TerminalIcon, ChevronDown, ChevronUp } from 'lucide-react'
import { ArtifactCard } from './ArtifactCard'
import { CloseGlyph } from '../../ui/primitives'
import { CardActionBar } from '../../ui/CardActionBar'
import { actionContext, cardActions, entryAction, entryLabel } from './cardActions'
import { CardSheet } from './CardSheet'
import { TaskTimeline } from './TaskTimeline'
import { taskProgress, type TaskProgress } from './taskFlowModel'
import { TaskProgressSummary } from './TaskProgressStrip'
import { useTaskEvents } from './useTaskEvents'
import { useStickToBottom } from './useStickToBottom'
import { BackToBottomButton, RunningStrip, TimelineSkeleton } from './DialogueMotionParts'
import { AnimatePresence, dialogueMotion, dialogueTransition, motion, peekPanelMotion, useReduceMotion } from './boardMotion'
import { useIsPresent } from 'motion/react'
import { MulticaActivityFeed, MulticaCommentComposer } from './MulticaActivityFeed'
import { HudViews } from './HudViews'
import { ActorAvatar } from '../../vendor/multica/components/actor-avatar'
import { buildFeed } from './activityFeedAdapter'
import { feedKernelActivity } from './feedKernelActivity'
import { attachmentKey, validateFile, type ComposerAttachment } from './composerAttachments'
import { uid } from '../../lib/ids'
import { TaskRunBlock } from './SubTaskList'
import { useT } from '../../vendor/multica/product/shims/i18n'
import { PriorityPicker } from './PriorityPicker'

function stateTone(state: WorkItemDto['state']): string {
  if (state === 'working' || state === 'queued') return 'running'
  if (state === 'waiting') return 'attention'
  if (state === 'failed' || state === 'cancelled') return 'archived'
  return 'done'
}

/** Step4 W1 · peek 里的可写优先级 pill。复用同一个原生选择器主题，
 * 选中一项仍走 transport.setTaskPriority(item.id, priority, uid('cmd'))；
 * 成功后卡片由内核已有的 SSE task upsert 更新，这里不写任何本地 store。 */
function PriorityPill({ item, transport, connected }: {
  readonly item: WorkItemDto
  readonly transport: KernelTransport
  readonly connected: boolean
}) {
  const [pending, setPending] = useState(false)
  const priority = ([0, 1, 2, 3] as const).find(level => level === item.priority)
  const choose = (priority?: TaskPriority) => {
    if (priority === undefined || priority === item.priority || pending || !connected) return
    setPending(true)
    void transport.setTaskPriority(item.id, priority, uid('cmd'))
      .catch(() => { /* 失败时卡片保持内核原值，由下一次 SSE 推送纠正 */ })
      .finally(() => setPending(false))
  }
  return <PriorityPicker pill data-kernel-pill="priority" label={`调整优先级：${item.goal}`}
    value={priority} onChange={choose} disabled={!connected} busy={pending} />
}

/* Step3 cut4 · status-driven header chip for the task dialog peek.
 * Shallow copy of packages/views/issues/components/issue-agent-header-chip.tsx
 * (ActiveChip): avatar + label only. The donor's Popover / ActiveTaskRow /
 * Transcript / BorderBeam are NOT ported — they need upstream queries this cut
 * does not add. Data comes from props already in hand: the open `item` plus
 * `tasks` whose parent_task_id is item.id (same scope as SubTaskList). */

/** Only an actual lease identifies today's worker. Older cards had flat fields. */
function workerLabel(item: WorkItemDto): string {
  if (item.active_job?.job_state === 'leased') return item.active_job.worker_name || item.active_job.worker_id || '工作机'
  const extra = item as { worker_name?: string | null; executor?: string | null }
  return extra.worker_name || extra.executor || 'worker'
}

export function PeekWorkingChip({ item, tasks }: {
  readonly item: WorkItemDto
  readonly tasks: readonly WorkItemDto[]
}) {
  const inScope = [item, ...tasks.filter(task => task.parent_task_id === item.id && task.session_id === item.session_id)]
  const running = inScope.filter(task => task.state === 'working' && (task.active_job === undefined ||
    task.active_job?.job_state === 'leased' && task.active_job.worker_id && !task.active_job.completed_at))
  const queued = inScope.filter((task) => task.state === 'queued')
  if (running.length === 0 && queued.length === 0) return null
  const anyRunning = running.length > 0
  // One display name = one executor.
  const names = [...new Set((anyRunning ? running : queued).map(workerLabel))]
  const label = names.length === 1
    ? `${names[0]} ${anyRunning ? '在工作' : '排队中'}`
    : `${names.length} 个智能体${anyRunning ? '工作中' : '排队中'}`
  return (
    <span
      className={`relative flex h-9 min-w-9 max-w-[11rem] items-center justify-center gap-1.5 rounded-md px-2 text-muted-foreground outline-none transition-colors md:h-7 md:min-w-0 md:justify-start md:px-1.5${anyRunning ? ' bg-brand/4' : ''}`}
      data-mc="issue-agent-header-chip"
      data-chip-state={anyRunning ? 'running' : 'queued'}
    >
      {names.length === 1 ? (
        <ActorAvatar name={names[0]} actorType="agent" size="sm" className={anyRunning ? undefined : 'opacity-50'} />
      ) : (
        <span className="flex shrink-0 items-center -space-x-1.5">
          {names.slice(0, 3).map((name) => (
            <span key={name} className="inline-flex rounded-full ring-2 ring-background">
              <ActorAvatar name={name} actorType="agent" size="sm" className={anyRunning ? undefined : 'opacity-50'} />
            </span>
          ))}
        </span>
      )}
      {/* No `hidden md:inline`: md is a viewport breakpoint and the peek is only 520px wide. */}
      <span className={`min-w-0 truncate text-caption ${anyRunning ? 'text-brand' : 'text-muted-foreground'}`}>{label}</span>
    </span>
  )
}

/* Step3 dialog rework · IssuePeekNav in the peek's leading slot.
 *
 * Donor: packages/views/issues/components/issue-peek.tsx:401 passes
 * `<IssuePeekNav scopeLabel={scopeLabel} />` as IssueDetail's `leadingAction`;
 * the component itself is :578-624. `scopeLabel` is undefined in Pivot (the
 * donor's MessageSquare pill names a conversation scope Pivot has no concept
 * of), so this is the donor's no-scopeLabel branch: ChevronUp / ChevronDown
 * ghost icon-sm buttons in `text-muted-foreground`, then `index / total` in
 * `ml-1 text-caption tabular-nums text-muted-foreground`.
 *
 * Position: donor reads `useIssuePeekPosition()` (surface/peek-context.tsx
 * :85-110 `locateInColumns`), i.e. the 1-based index of the peeked issue in
 * the column the view published, with prev/next as the neighbours in that
 * column. Pivot has one ordered list — the `tasks` prop MissionControlStage
 * already passes (`tasks={view.items}`, :374) — so index / total / prev / next
 * come from the open `item`'s place in that list, and stepping calls the
 * `onSelectTask` prop it already passes (:384). MissionControlStage is not
 * touched.
 *
 * `disabled={!target}` and `onClick={() => target && actions.open(target)}`
 * are the donor's own lines; a direction at the end of the list has no target.
 *
 * Not ported: `Maximize2` (donor :627-670 is a link to the full issue page —
 * Pivot has no task page), the J / K shortcut keycaps, and the tooltip (the
 * donor's Tooltip wrapper only adds the label + shortcut keycaps; the buttons
 * keep `aria-label`). */
const PEEK_NAV_BUTTON_BASE =
  'group/button inline-flex shrink-0 items-center justify-center rounded-button border border-transparent bg-clip-padding text-body font-medium whitespace-nowrap transition-[color,background-color,border-color,box-shadow,translate] outline-none select-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 active:not-aria-[haspopup]:translate-y-px disabled:pointer-events-none disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 dark:aria-invalid:border-destructive/50 dark:aria-invalid:ring-destructive/40 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*=\'size-\'])]:size-4.5'
const PEEK_NAV_BUTTON_GHOST =
  'hover:bg-muted hover:text-foreground active:bg-surface-selected aria-expanded:bg-muted aria-expanded:text-foreground dark:hover:bg-muted/50'
const PEEK_NAV_BUTTON_ICON_SM =
  'size-[var(--button-height-sm)] rounded-button-sm in-data-[slot=button-group]:rounded-lg'

export function IssuePeekNav({ item, tasks, onSelectTask }: {
  readonly item: WorkItemDto
  readonly tasks: readonly WorkItemDto[]
  readonly onSelectTask?: (child: WorkItemDto) => void
}) {
  const { t } = useT('issues')
  const index = tasks.findIndex((task) => task.id === item.id)
  // No place in the list (the open task is not in the published order): the
  // donor renders nothing in that case (`position &&`).
  if (index < 0) return null
  const previous = index > 0 ? tasks[index - 1] : null
  const next = index < tasks.length - 1 ? tasks[index + 1] : null
  const steps = [
    { label: t(($: any) => $.peek.previous), icon: ChevronUp, target: previous },
    { label: t(($: any) => $.peek.next), icon: ChevronDown, target: next },
  ]
  return (
    <div className="flex shrink-0 items-center" data-peek-nav>
      {steps.map(({ label, icon: Icon, target }) => (
        <button
          key={label}
          type="button"
          data-slot="button"
          aria-label={label}
          title={label}
          disabled={!target}
          onClick={() => target && onSelectTask?.(target)}
          className={`${PEEK_NAV_BUTTON_BASE} ${PEEK_NAV_BUTTON_GHOST} ${PEEK_NAV_BUTTON_ICON_SM} text-muted-foreground`}
        >
          <Icon />
        </button>
      ))}
      <span className="ml-1 text-caption tabular-nums text-muted-foreground">
        {`${index + 1} / ${tasks.length}`}
      </span>
    </div>
  )
}

/* SA-38 · Multica vendor copy for peek-internal controls:
 * packages/views/issues/components/issue-peek.tsx (IssuePeekNav / IssuePeekTrailingActions,
 * buttonVariants ghost size="icon-sm", h-12 shrink-0 gap-1 border-b, PAGE_GUTTER, key={issueId});
 * packages/views/issues/components/issue-detail.tsx (BreadcrumbHeader `actions` group, Button
 * variant="outline" size="sm", after:ml-1 after:h-4 after:w-px after:bg-border, DetailStateBar,
 * CommentInput key={id} / sticky bottom-0 bg-background pb-4, composer dock);
 * packages/ui/styles/tokens.css + theme-variables.css (--ds-button-height-sm, --ds-radius-button-sm,
 * --ds-text-caption, --ds-border, --ds-surface, --ds-ease-out, --ds-dur-fast).
 * Kernel handlers are reconnected, not invented: enterWalker / continueTask / cardActions. */

/** 任务要求 / 最新结果 / 产物 / 进度 / 底部元信息。 */
function TaskDetailBody({ item, progress, transport, revision, contentRef, onContinue, peek = false, feed, onDetail, feedStatus, gateAction, onGateAction, onUpload, feedSubmit, consoleState, kernelEvents, onSelectTask, connected }: {
  /** SA-33: side peek lays the same kernel data out as the vendor detail peek —
   * title (text-title-lg semibold) → wrapping property pills → description → 动态. */
  readonly peek?: boolean
  readonly item: WorkItemDto
  readonly connected: boolean
  readonly progress: TaskProgress
  readonly transport: KernelTransport
  readonly revision: string
  readonly contentRef: (node: HTMLElement | null) => void
  readonly onContinue: (submission: MessageSubmissionDto) => Promise<MessageReceiptDto>
  /** SA-62: kernel-only Multica activity feed entries (TaskDetailDto.events). */
  readonly feed: readonly import('./activityFeedAdapter').FeedEntry[]
  readonly onDetail: (detail: TaskDetailDto | null, status: 'loading' | 'ready' | 'failed') => void
  readonly feedStatus: 'loading' | 'ready' | 'failed'
  readonly gateAction?: CardAction | null
  readonly onGateAction?: (action: CardAction) => void
  readonly onUpload?: (files: readonly File[]) => void
  /** ONE kernel submit adapter, shared by the peek feed composer and footer. */
  readonly feedSubmit: (text: string) => Promise<unknown>
  /** HY4 HUD: kernel state (messages / items / gates) for the four views. */
  readonly consoleState: {
    readonly messages: readonly MessageDto[]
    readonly items: readonly WorkItemDto[]
    readonly gates: readonly GateDto[]
  }
  /** Step3 cut2: the kernel events already fetched for this task (`kernelDetail.events`). */
  readonly kernelEvents: readonly TaskEventDto[]
  /** Step3 cut2: switch the open dialog to a sub-task in place (never opens a new page). */
  readonly onSelectTask?: (child: WorkItemDto) => void
}) {
  const { events, status, detail } = useTaskEvents(transport, item.id, revision)
  useEffect(() => onDetail(detail, status), [status, detail, onDetail])
  const result = item.state === 'done' ? item.latest_result : item.blocker || item.latest_result || item.next_action
  // Keep the full Markdown section. Do not repeat the same text in the strip.
  const unique = (value: string | null) => value === result?.trim() ? null : value
  const summary = { ...progress, action: unique(progress.action), result: unique(progress.result), failure: unique(progress.failure) }
  const label = item.state === 'failed' ? STATE_LABELS.failed : progress.label
  /* Step3 cut2: the kernel messages carry no "dispatched this task" marker, so the
   * run block hangs under the FIRST assistant comment in the timeline (the 小组长
   * row), per the cut's fallback rule. */
  const dispatchCommentId = feed.find((entry) => entry.type === 'comment' && entry.actor_id === 'super-agent')?.id ?? null
  const resultLabel = item.state === 'failed' ? '失败原因' : item.state === 'cancelled' ? '取消原因' : item.blocker ? '受阻原因' : item.latest_result ? '最新结果' : item.next_action ? '下一步' : '任务状态'
  const updated = new Date(item.updated_at).toLocaleString('zh-CN', { hour12: false })
  if (peek) {
    return (
      <div className="mission-modal-body__page mission-peek__page" ref={contentRef} data-peek-detail>
        <h1 className="mission-peek__title" id="mission-peek-title" data-kernel-pill="goal">{item.goal}</h1>
        <div className="mission-peek__pills" data-peek-pills>
          {/* W-A08: pills all come from WorkItemDto, same labels as the board. */}
          <span className={`mission-peek__pill mission-action-badge is-${stateTone(item.state)}`} data-kernel-pill="state"><span className="mission-action-badge__dot" aria-hidden="true" />{label}</span>
          {progress.label === '受阻' && item.blocker && <span className="mission-peek__pill" data-kernel-pill="blocker" title={item.blocker}>受阻</span>}
          <PriorityPill item={item} transport={transport} connected={connected} />
          <span className="mission-peek__pill">{item.plugin}</span>
          {item.repo ? <span className="mission-peek__pill">{item.repo}</span> : null}
          <span className="mission-peek__pill" data-kernel-pill="access">{accessLabel(item.access)}</span>
          <time className="mission-peek__pill" dateTime={item.updated_at}>{updated}</time>
          {item.iteration > 1 ? <span className="mission-peek__pill">第 {item.iteration} 轮</span> : null}
        </div>
        {/* W-A08: goal is the peek title (data-kernel-pill="goal" on the h1)
            above; this description is the kernel's blocker / latest_result /
            next_action, using the same labels as the board. */}
        {result && (
          <section className="mission-peek__description" aria-label={resultLabel}>
            <Markdown className="focus-turn__prose" text={result} />
          </section>
        )}
        <TaskProgressSummary progress={summary} />
        {item.artifacts.length > 0 ? (
          <section className="mission-task-evidence" aria-labelledby="mission-task-artifacts-label">
            <h3 id="mission-task-artifacts-label" className="focus-prompt-card__label">任务产物</h3>
            <div className="mission-card__evidence" data-task-artifact-cards>
              {item.artifacts.map((artifact) => (
                <ArtifactCard key={artifact.sha256} artifact={artifact} href={transport.resolveHref(artifact.uri)} transport={transport} />
              ))}
            </div>
          </section>
        ) : null}
        {/* W-A01: ONE Multica activity surface driven ONLY by kernel
            TaskDetailDto.events; kernel=true hides the demo story/gallery/PR
            fixture. The sticky bottom composer is the drawer footer below. */}
        {/* HY4 HUD: four Multica line tabs at the top of the drawer content.
            The donor feed (and its ONE sticky composer) stays the 对话 column. */}
        <HudViews state={consoleState} item={item} events={kernelEvents} onSelectTask={onSelectTask}
          conversation={
            <MulticaActivityFeed entries={feed} issueId={item.id} kernel status={feedStatus}
              gateAction={gateAction} onGateAction={onGateAction} onUpload={onUpload}
              onSubmit={feedSubmit} composer
              afterComment={(entry) => (peek && entry.id === dispatchCommentId ? <TaskRunBlock item={item} events={kernelEvents} /> : null)} />
          } />
      </div>
    )
  }
  return (
    <div className="mission-modal-body__page" ref={contentRef}>
      {/* SA-44 REWORK + W-A01: ONE kernel-only Multica activity surface
          (modal variant keeps its own sticky footer composer). */}
      <MulticaActivityFeed entries={feed} issueId={item.id} kernel status={feedStatus}
        gateAction={gateAction} onGateAction={onGateAction}
        onSubmit={async (text) => {
          await onContinue({ client_message_id: `sa62-${uid('msg')}`, text, task_ref: item.id, attachments: [] })
        }} composer={false} />
      <div className="mission-task-meta">
        <span className={`mission-action-badge is-${stateTone(item.state)}`}><span className="mission-action-badge__dot" aria-hidden="true" />{label}</span>
        <time className="mission-task-meta__time" dateTime={item.updated_at}>{updated}</time>
      </div>

      <section className="focus-prompt-card" aria-labelledby="mission-task-goal-label">
        <h3 id="mission-task-goal-label" className="focus-prompt-card__label">任务要求</h3>
        <p className="focus-prompt-card__body">{item.goal}</p>
      </section>

      {result && <section className="focus-turn" aria-labelledby="mission-task-result-label">
        <h3 id="mission-task-result-label" className="focus-prompt-card__label">{resultLabel}</h3>
        <Markdown className="focus-turn__prose" text={result} />
      </section>}

      {item.artifacts.length > 0 ? (
        <section className="mission-task-evidence" aria-labelledby="mission-task-artifacts-label">
          <h3 id="mission-task-artifacts-label" className="focus-prompt-card__label">任务产物</h3>
          <div className="mission-card__evidence" data-task-artifact-cards>
            {item.artifacts.map((artifact) => (
              <ArtifactCard key={artifact.sha256} artifact={artifact} href={transport.resolveHref(artifact.uri)} transport={transport} />
            ))}
          </div>
        </section>
      ) : null}

      <section className="mission-task-steps" aria-labelledby="mission-task-steps-label">
        <h3 id="mission-task-steps-label" className="focus-prompt-card__label">执行进度</h3>
        {status === 'loading' ? <TimelineSkeleton /> : null}
        {status === 'failed' ? <p className="timeline__empty is-error" role="alert">执行步骤读取失败，请稍后重试。</p> : null}
        {status === 'ready' ? <TaskTimeline events={events} item={item} progress={summary} /> : null}
      </section>

      <dl className="mission-task-facts">
        <div><dt>权限</dt><dd>{accessLabel(item.access)}</dd></div>
        <div><dt>优先级</dt><dd>P{item.priority}</dd></div>
        <div><dt>插件</dt><dd>{item.plugin}</dd></div>
      </dl>
    </div>
  )
}

export function MissionTaskModal({
  item,
  gate,
  connected,
  onClose,
  onContinue,
  transport,
  tasks,
  preferences,
  settings,
  dispatch,
  activeTurnId,
  activeTurnStatus,
  dispatchedTurnId,
  lastTurnStatus = null,
  onConfigureModel,
  onRunAction,
  onEnterWalker,
  onSelectTask,
  gates = [],
  revision = '',
  variant = 'modal',
  messages = [],
  consoleState,
}: {
  readonly item: WorkItemDto
  readonly gate?: GateDto
  readonly connected: boolean
  readonly onClose: () => void
  readonly onContinue: (submission: MessageSubmissionDto) => Promise<MessageReceiptDto>
  readonly transport: KernelTransport
  readonly tasks: readonly WorkItemDto[]
  readonly preferences: Readonly<Record<string, string>>
  readonly settings?: SettingsDto | null
  readonly dispatch?: ConsoleDispatch
  readonly activeTurnId: string | null
  readonly activeTurnStatus: 'pending' | 'processing' | null
  readonly dispatchedTurnId: string | null
  readonly lastTurnStatus?: { turnId: string; status: MessageReceiptDto['status'] } | null
  readonly onConfigureModel: () => void
  readonly onRunAction?: (action: CardAction, text?: string) => void
  /** SA-38: kernel hooks moved off the board card into the peek. */
  readonly onEnterWalker?: (item: WorkItemDto) => void
  /** Step3 cut2: switch the open dialog to a sub-task in place; never goes through
   * `openTask`, whose same-id toggle would close the dialog. */
  readonly onSelectTask?: (child: WorkItemDto) => void
  readonly gates?: readonly GateDto[]
  /** Stamp of the open task row; it changes on every SSE task push for this task, so the timeline refreshes in place. */
  readonly revision?: string
  /** SA-33: `peek` renders the same detail shell as a floating right side panel (no backdrop,
   * non-modal, copied slide motion) instead of the centred dialog. */
  readonly variant?: 'modal' | 'peek'
  /** W-A09: `store.messages`; only messages bound to this task enter the feed. */
  readonly messages?: readonly MessageDto[]
  /** HY4 HUD: kernel state for the four views; optional for legacy callers/tests. */
  readonly consoleState?: {
    readonly messages: readonly MessageDto[]
    readonly items: readonly WorkItemDto[]
    readonly gates: readonly GateDto[]
  }
}) {
  void [preferences, dispatch, activeTurnId, activeTurnStatus, dispatchedTurnId, lastTurnStatus, onConfigureModel]
  const isPeek = variant === 'peek'
  const closeRef = useRef<HTMLButtonElement>(null)
  const dialogRef = useRef<HTMLDivElement>(null)
  const reduce = useReduceMotion()
  const { scrollRef, contentRef, showButton, scrollToBottom } = useStickToBottom()
  // SA-38: the card's local confirmation sheet is now a peek-internal drawer.
  const [sheetAction, setSheetAction] = useState<CardAction | null>(null)
  // SA-62 W0 W-A01: the display feed is KERNEL ONLY. TaskDetailBody's
  // useTaskEvents reports the whole GET /user/tasks/{id} body (events + gates +
  // task); feedKernelActivity maps it and buildFeed's story prepend is OFF.
  const [loaded, setKernelDetail] = useState<TaskDetailDto | null>(null)
  const kernelDetail = loaded?.task.id === item.id && loaded.task.session_id === item.session_id ? loaded : null
  const [feedStatus, setFeedStatus] = useState<'loading' | 'ready' | 'failed'>('loading')
  const onDetail = useCallback((detail: TaskDetailDto | null, status: 'loading' | 'ready' | 'failed') => {
    setKernelDetail(detail); setFeedStatus(status)
  }, [])
  const feed = useMemo(() => buildFeed(feedKernelActivity({
    item, events: kernelDetail?.events ?? [], gates: kernelDetail?.gates ?? gates, messages,
  }), false), [item, kernelDetail, gates, messages])
  /** W-A03: gate rows resolve through the peek CardSheet → onRunAction →
   * cardActionRunner.resolveGate. Gate UI never returns to the card face. */
  const gateAction = useMemo(() => cardActions(item, gates).find((action) => action.id.startsWith('gate:')) ?? null, [item, gates])
  /** W-A04: donor composer's file button → KernelTransport.uploadAttachment;
   * the ready handles join the peek's next sendMessage submission. */
  const [uploads, setUploads] = useState<readonly ComposerAttachment[]>([])
  const onUpload = useCallback((files: readonly File[]) => {
    for (const file of files) {
      if (validateFile(file)) continue
      const key = attachmentKey(file)
      setUploads((current) => [...current, { key, file, state: 'uploading' }])
      void transport.uploadAttachment(file, file.name).then((uploaded) => {
        setUploads((current) => current.map((entry) => entry.key === key ? { ...entry, state: 'ready', uploaded } : entry))
      }).catch(() => {
        setUploads((current) => current.map((entry) => entry.key === key ? { ...entry, state: 'failed' } : entry))
      })
    }
  }, [transport])
  /** ONE kernel submit adapter for the peek's Multica CommentInput. */
  // W-A05: dispatch.sendMessage with task_ref pinned to item.id (never global).
  const feedSubmit = useCallback(async (text: string) => {
    const attachments = uploads.filter((entry) => entry.state === 'ready' && entry.uploaded)
      .map((entry) => ({ handle: entry.uploaded!.handle }))
    const receipt = await onContinue({ client_message_id: `sa62-${uid('msg')}`, text, task_ref: item.id, attachments })
    setUploads([])
    return receipt
  }, [onContinue, item.id, uploads])
  const progress = useMemo(() => taskProgress(item, kernelDetail?.events ?? [], {
    gates: kernelDetail?.gates ?? (gate ? [...gates, gate] : gates), connected, paused: settings?.paused,
    detailState: !kernelDetail && feedStatus === 'ready' ? 'loading' : feedStatus,
  }), [item, kernelDetail, gate, gates, connected, settings?.paused, feedStatus])
  // Kernel `item.actions` are the source for every surface below; their ids (`gate:<gate_id>:<decision>`,
  // `cancel`, `followup:<i>`) reach the kernel untouched. The CardActionBar is the decision row, so it shows the
  // open gate's actions only — a task-level `cancel` stays in the peek sheet (SA-62).
  const peekActions = cardActions(item, gates)
  const actions = gate ? peekActions.filter((action) => action.kind === 'command' && action.id.startsWith('gate:')) : []
  const sheetActions = peekActions.filter((action) => action.kind === 'command' || action.kind === 'sheet')
  const capsuleAction = entryAction(item, gates)
  const entry = entryLabel(item, gates)
  useEffect(() => {
    if (sheetAction && !sheetActions.some((action) => action.id === sheetAction.id)) setSheetAction(null)
  }, [sheetActions, sheetAction])
  const prevItemId = useRef(item.id)
  useEffect(() => {
    if (prevItemId.current !== item.id) { prevItemId.current = item.id; setSheetAction(null) }
  }, [item.id])
  const gateText = gateLabel(gate?.kind)
  const identity = item.repo || 'Pivot'
  const handleComposerKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      onClose()
    }
  }
  void handleComposerKeyDown

  useEffect(() => {
    if (!isPeek) closeRef.current?.focus({ preventScroll: true })
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') {
        if (event.defaultPrevented || event.target instanceof Element && event.target.closest('[role="menu"], .mission-composer__preview')) return
        event.preventDefault()
        onClose()
        return
      }
      if (event.key !== 'Tab' || isPeek) return
      const focusable = dialogRef.current?.querySelectorAll<HTMLElement>('button:not(:disabled), textarea:not(:disabled), a[href], [tabindex="0"]')
      if (!focusable?.length) return
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus({ preventScroll: true })
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus({ preventScroll: true })
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [onClose, isPeek])

  // While the exit animation plays the closing panel no longer takes clicks.
  const isPresent = useIsPresent()
  const body = (
    <>
        {/* Vendor DetailStateBar / BreadcrumbHeader: ONE h-12 header holds the breadcrumb leaf
         * and the trailing actions group (issue-detail.tsx:961, :3864/:3884; issue-peek.tsx
         * IssuePeekTrailingActions gap-1). SA-38 kernel buttons live in that same group.
         * Peek: the donor leaf is `issue.identifier` (a MUL-123 product number, issue-detail.tsx
         * :3785-3789) and the segments are real containers only. Pivot has neither, so the
         * peek renders no crumb — not a title, which the donor shows below the header. */}
        <header className="mission-modal-bar">
          {!isPeek ? (
            <div className="mission-modal-bar__title-wrap">
              <h2 id="mission-task-modal-title" title={item.goal}>{item.goal}</h2>
              <span className="mission-modal-bar__meta">{identity}{item.iteration > 1 ? ` · 第 ${item.iteration} 轮` : ''}</span>
            </div>
          ) : null}
          {isPeek && onSelectTask ? <IssuePeekNav item={item} tasks={tasks} onSelectTask={onSelectTask} /> : null}
          {isPeek && (progress.state === 'running' || progress.state === 'waiting' && item.state === 'queued' && !gate) ? <PeekWorkingChip item={item} tasks={tasks} /> : null}
          {/* 「查看详情…」 inside the already-open detail peek is redundant: no confirm sheet for it. */}
          {isPeek && (onEnterWalker || (entry && capsuleAction && capsuleAction.id !== 'sheet:detail') || (sheetActions.length > 0 && onRunAction)) ? (
            <div className="mission-peek__actions" data-peek-kernel-actions>
              {onEnterWalker ? (
                <button type="button" className="mission-peek__action" data-mission-walker-jump title="打开与该任务相同工作区的交互会话" onClick={() => onEnterWalker(item)}>
                  <TerminalIcon size={12} aria-hidden="true" />进入工作机…
                </button>
              ) : null}
              {entry && capsuleAction && capsuleAction.id !== 'sheet:detail' ? (
                <button type="button" className={`mission-peek__action${capsuleAction.tone === 'danger' ? ' is-danger' : ''}`} data-peek-entry onClick={() => setSheetAction(capsuleAction)}>{entry}</button>
              ) : null}
              {sheetActions.length > 0 && onRunAction ? (
                <div className="mission-peek__action-alt" aria-label="其他操作">
                  {sheetActions.filter((action) => action.id !== capsuleAction?.id).map((action) => (
                    <button type="button" key={action.id} className="mission-peek__action is-quiet" onClick={() => setSheetAction(action)}>{action.label}</button>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}
          <button ref={closeRef} type="button" className="mission-modal-bar__btn" aria-label="关闭" title="关闭弹窗 (Esc)" onClick={onClose}>
            <CloseGlyph />
          </button>
        </header>

        <div className="mission-modal-body" ref={scrollRef}>
          <TaskDetailBody key={item.id} item={item} progress={progress} transport={transport} revision={revision} contentRef={contentRef} onContinue={onContinue} peek={isPeek} feed={feed} onDetail={onDetail} feedStatus={feedStatus} gateAction={gateAction} onGateAction={(action) => setSheetAction(action)} onUpload={onUpload} feedSubmit={feedSubmit} consoleState={consoleState ?? { messages, items: tasks, gates }} kernelEvents={kernelDetail?.events ?? []} onSelectTask={onSelectTask} connected={connected} />
          <AnimatePresence initial={false}>
            {showButton ? (
              <motion.div key="back-to-bottom" className="mission-modal-bottom-anchor" initial={reduce ? false : dialogueMotion.bottomButton.initial} animate={dialogueMotion.bottomButton.animate} exit={dialogueMotion.bottomButton.exit} transition={dialogueTransition('bottomButton', reduce)}>
                <BackToBottomButton onClick={scrollToBottom} />
              </motion.div>
            ) : null}
          </AnimatePresence>

          {gate && actions.length > 0 && onRunAction ? (
            <div className="mission-modal-decision">
              <section className="decision" aria-label="需要你决定">
                <div className="decision__head">
                  <span className="dot" data-state="attention" aria-hidden="true" />
                  {gateText}
                </div>
                <CardActionBar actions={actions} context={actionContext(item, [gate], actions[0])} disabled={!connected} hint={gateText} onRun={onRunAction} resolveHref={(href) => transport.resolveHref(href)} />
              </section>
            </div>
          ) : null}
        </div>

        {/* SA-38 · the card's confirmation sheet is now a peek-internal drawer (same CardSheet
         * kernel component, vendor issue-detail.tsx dialog/drawer treatment). */}
        {sheetAction && onRunAction ? (
          <div className="mission-peek__sheet" data-peek-card-sheet>
            <CardSheet
              key={sheetAction.id}
              item={item}
              gate={gate}
              actions={sheetActions}
              initial={sheetAction}
              connected={connected}
              onRun={(action, text) => { setSheetAction(null); onRunAction(action, text) }}
              onClose={() => setSheetAction(null)}
            />
          </div>
        ) : null}

        {/* Kept mounted as an inert compatibility seam. TaskProgressSummary is
            the sole task status surface and avoids a duplicate running strip. */}
        <RunningStrip activity={null} reduce={reduce} running={false} />

        {/* SA-44 REWORK · ONE sticky Multica CommentInput on the right surface.
         * issue-detail.tsx sticky bottom-0 bg-background pb-4; the Multica
         * comment-input.tsx frame + h-9 toolbar + QUIET_SEND_CLASS. Kernel:
         * onContinue → dispatch.sendMessage with task_ref pinned to this task. */}
        {!isPeek ? (
        <div className="sticky bottom-0 z-10 bg-background pb-4 shrink-0 px-6 pt-2 mission-modal-composer" data-mc="peek-composer">
          <MulticaCommentComposer key={item.id} issueId={item.id} onSubmit={feedSubmit} disabled={!connected} onAttach={onUpload} />
        </div>
        ) : null}
    </>
  )
  if (isPeek) {
    const pm = peekPanelMotion(reduce)
    return (
      <motion.aside
        ref={dialogRef}
        className="mission-peek"
        data-mission-peek="open"
        data-mission-task-modal="peek"
        role="dialog"
        aria-modal="false"
        aria-labelledby="mission-peek-title"
        style={isPresent ? undefined : { pointerEvents: 'none' }}
        initial={pm.initial}
        animate={pm.animate}
        exit={pm.exit}
      >
        {body}
      </motion.aside>
    )
  }
  return (
    <div className="pivot-modal-backdrop mission-modal-backdrop" data-mission-task-modal="open" onClick={onClose}>
      <div ref={dialogRef} className="mission-modal-dialog" role="dialog" aria-modal="true" aria-labelledby="mission-task-modal-title" onClick={(event) => event.stopPropagation()}>
        {body}
      </div>
    </div>
  )
}
