/* Step3 cut2 · 子任务行（只展示）+ 任务对话框内的执行过程块。
 *
 * 展示出处（只抄展示 JSX / class，不接上游 hook）：
 *   - SubIssueRow: /workspace/multica/packages/views/issues/components/issue-detail.tsx ~562–773
 *     （StatusIcon `h-[15px] w-[15px] shrink-0`、`text-caption text-muted-foreground tabular-nums shrink-0`
 *      编号、`text-body truncate` 标题；行 `flex items-center gap-2.5 px-3 py-2 hover:bg-accent/50
 *      transition-colors group/row`）。上游的 StatusPicker / AssigneePicker / 优先级⇄checkbox /
 *      IssueActionsContextMenu / AppLink 一律不接：行内编辑、选择、右键菜单、新开页都不做。
 *   - InlineCommentRun: ./shims/inline-comment-run（上游 inline-comment-run.tsx ~313–383 + ~248–260）。
 *
 * 没有自写样式：class 全部来自上游 vendor 树（Tailwind / token），无新增 CSS。
 */
import { cn } from '../../vendor/multica/components/cn'
import { StatusIcon } from '../../vendor/multica/product/status-icon'
import { InlineCommentRun, type InlineCommentRunData, type InlineCommentRunStep } from '../../vendor/multica/product/shims/inline-comment-run'
import { kernelEventsWithoutHeartbeats, kernelStateLabel } from './activityFeedAdapter'
import type { TaskEventDto, WorkItemDto } from '../../contracts/api'

/** Kernel `WorkItemDto.state` → Multica 内建状态 key（StatusIcon 按 key 解析 category）。 */
const KERNEL_STATUS_KEY: Record<WorkItemDto['state'], string> = {
  queued: 'todo',
  working: 'in_progress',
  waiting: 'blocked',
  done: 'done',
  failed: 'cancelled',
  cancelled: 'cancelled',
}

/** 上游 SubIssueRow 的 `issueBehavesAsAny(child, ['done', 'closed'])`：做完的行标题走 muted。 */
const DONE_STATES: ReadonlySet<WorkItemDto['state']> = new Set<WorkItemDto['state']>(['done', 'cancelled'])

/** 执行方：worker_name → executor → worker。`WorkItemDto` 的契约里这两个字段还没有，
 * 所以按可选字段读，缺了就落到 'worker'。 */
function workerLabel(item: WorkItemDto): string {
  const extra = item as { worker_name?: string | null; executor?: string | null }
  return extra.worker_name || extra.executor || 'worker'
}

/** 只在任务对话框里用（MissionTaskModal peek），不影响 GlobalSuperAgentDrawer。 */
export function TaskRunBlock({ item, events }: { readonly item: WorkItemDto; readonly events: readonly TaskEventDto[] }) {
  const steps: readonly InlineCommentRunStep[] = kernelEventsWithoutHeartbeats(events).map((event) => ({
    id: event.id, kind: event.kind, summary: event.summary, actor: event.actor, occurred_at: event.occurred_at,
  }))
  const last = steps.length > 0 ? steps[steps.length - 1] : null
  const data: InlineCommentRunData = {
    name: workerLabel(item),
    statusKey: KERNEL_STATUS_KEY[item.state] ?? item.state,
    statusText: kernelStateLabel(item.state),
    latestStep: last ? last.summary : null,
    steps,
  }
  return <InlineCommentRun data={data} />
}

export function SubTaskRow({ child, onSelect }: { readonly child: WorkItemDto; readonly onSelect: (child: WorkItemDto) => void }) {
  const isDone = DONE_STATES.has(child.state)
  return (
    <button type="button" onClick={() => onSelect(child)}
      className="flex w-full items-center gap-2.5 px-3 py-2 text-left hover:bg-accent/50 transition-colors group/row"
      data-sub-task-row={child.id}>
      <StatusIcon status={KERNEL_STATUS_KEY[child.state] ?? child.state} className="h-[15px] w-[15px] shrink-0" />
      <span className="text-caption text-muted-foreground tabular-nums shrink-0">{child.id}</span>
      <span className="flex min-w-0 flex-1 items-center gap-1.5">
        <span className={cn('text-body truncate', isDone ? 'text-muted-foreground' : 'group-hover/row:text-foreground')}>
          {child.goal}
        </span>
      </span>
      <span className="shrink-0 truncate text-caption text-muted-foreground max-w-[30%]">
        {workerLabel(child)}
      </span>
    </button>
  )
}

/** 没有子任务就不渲染。 */
export function SubTaskList({ parent, tasks, onSelect }: {
  readonly parent: WorkItemDto
  readonly tasks: readonly WorkItemDto[]
  readonly onSelect: (child: WorkItemDto) => void
}) {
  const children = tasks.filter((task) => task.parent_task_id === parent.id)
  if (children.length === 0) return null
  return (
    <section aria-label="子任务" data-sub-tasks={parent.id} className="border-t border-border pt-3">
      <h3 className="text-caption text-muted-foreground">子任务 · {children.length}</h3>
      <div className="mt-1 flex flex-col">
        {children.map((child) => <SubTaskRow key={child.id} child={child} onSelect={onSelect} />)}
      </div>
    </section>
  )
}
