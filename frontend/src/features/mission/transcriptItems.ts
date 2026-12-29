import type { CSSProperties } from 'react'
import type { CardActionRequest, GateDto, WorkItemDto, WorkerNodeDto } from '../../contracts/api'
import type { PromptPreview } from './PromptBubble'
import type { ComposerContext } from './OrcaComposer'
import type { TurnStatusView } from '../../lib/turnStatus'
import { Bot, FileSearch, ListTodo, Terminal } from 'lucide-react'
import type { OrcaChatMessage, OrcaToolCall, OrcaTurnTiming, OrcaWorkerGroup } from './orcaChatAdapter'
import { activityRows, classifyTaskTranscript } from './chatLifecycle'
import type { OrcaTurnSlot } from './orcaTurnSlots'
import type { StageWidthMode } from '../../lib/stageWidthPrefs'

export const NATIVE_CHAT_APPEARANCE_ROOT_CLASS = 'native-chat-appearance bg-chat-canvas'

export const WORKER_DOCK_FLOAT_CLASS = 'pointer-events-none relative h-0 shrink-0'
/** Orca's `nativeChatAppearanceStyle()` at its default settings (13px text,
 * 14px UI, 20px line height, 12px code, comfortable 46rem column). */
export const NATIVE_CHAT_APPEARANCE_STYLE: CSSProperties = {
  '--chat-font-size': '13px',
  '--chat-ui-font-size': '14px',
  '--chat-line-height': '20px',
  '--chat-prose-line-height': '20px',
  '--chat-code-font-size': '12px',
  '--chat-content-max-width': 'min(47rem, 100%)',
  '--chat-inline-code-ratio': `${12 / 13}em`,
  '--chat-estimated-line-height': 22,
  '--chat-estimated-chars-per-line': 96,
  '--chat-estimated-spacing-scale': 1,
  '--chat-code-font-family': 'var(--font-mono)',
  '--chat-font-family': 'var(--font-sans)',
  '--chat-foreground-mix': '88%',
  '--chat-strong-mix': '98%',
} as CSSProperties

/* ── The chat surface itself ───────────────────────────────────────────────── */

export interface OrcaChatViewProps {
  readonly resultAction?: React.ReactNode
  readonly workActivity?: React.ReactNode
  readonly outbox?: readonly React.ReactNode[]
  readonly onOpenTask?: (item: WorkItemDto) => void
  readonly onAction?: (request: CardActionRequest) => Promise<void>
  readonly dispatchGates?: readonly GateDto[]
  readonly composer?: ComposerContext
  readonly title: string
  readonly messages: readonly OrcaChatMessage[]
  readonly timings?: readonly OrcaTurnTiming[]
  readonly foldWorker?: boolean
  readonly working?: boolean
  readonly workerGroups?: readonly OrcaWorkerGroup[]
  /** Kernel `task` items dispatched by a turn, for Orca's runAgent clause. */
  readonly dispatchedTasks?: ((turnId: string) => readonly OrcaToolCall[]) | null
  /** Turns whose assistant `task_ref` blocks prove a durable roster/task row. */
  readonly dispatchedTurnKeys?: ReadonlySet<string>
  readonly onSend: (text: string, handles?: readonly string[], preview?: PromptPreview) => Promise<unknown>
  readonly onStop?: () => void
  readonly onClose?: () => void
  readonly seed?: string | null
  /** Stable key for disclosures (Orca's memoryKey). */
  readonly memoryKey: string
  readonly taskId?: string
  readonly taskState?: WorkItemDto['state']
  readonly artifactCount?: number
  readonly turnStatus?: TurnStatusView
  readonly onOpenDeliverables?: () => void
  readonly readyAgentCount?: number
  readonly mainModel?: string
  readonly workers?: readonly WorkerNodeDto[]
  readonly onOpenExecutors?: () => void
  readonly stageWidthMode?: StageWidthMode
  readonly onStageWidthToggle?: () => void
  readonly onReeditDraft?: (text: string) => void
  readonly onRegenerateTurn?: (promptText: string) => void
}

export const GLOBAL_STARTERS = [
  { icon: Bot, title: '查看在线 Agent 与模型', desc: '核对本机主机、可用 CLI 与默认策略', text: '我现在的执行机和可用 Agent 有哪些？分别配了什么模型和权限？' },
  { icon: ListTodo, title: '梳理当前看板进度', desc: '汇总进行中、待审批与下一步优先项', text: '帮我查看当前看板上的任务进度和待处理事项，并给出优先级建议。' },
  { icon: FileSearch, title: '派发只读调研任务', desc: '让后台 Agent 查阅资料并产出报告', seed: '帮我调研：' },
  { icon: Terminal, title: '派发代码修改任务', desc: '在隔离 worktree 中改代码并跑测试', seed: '帮我修改代码：' },
] as const

export function cssEscapeId(id: string): string {
  return typeof CSS !== 'undefined' && typeof CSS.escape === 'function' ? CSS.escape(id) : id
}
export const selectChatRow = (id: string) => `[data-chat-row-id="${cssEscapeId(id)}"]`
export function stripPreview(raw: string): string {
  return raw.replace(/```[\s\S]*?```/g, '[代码块]').replace(/`([^`]+)`/g, '$1').replace(/^[#>*\-\d.]+\s+/gm, '').replace(/[*_~]+/g, '').replace(/\s+/g, ' ').trim()
}

export type TranscriptItem =
  | { id: string; kind: 'row'; slot: OrcaTurnSlot }
  | { id: string; kind: 'activity'; group: OrcaChatMessage[] }
  | { id: string; kind: 'notes'; count: number }

/** Count the rows the user can see. Folded work still belongs to its prompt,
 * and a run of routine events remains a single disclosure across page edges. */
export function transcriptItems(
  slots: readonly OrcaTurnSlot[],
  messages: readonly OrcaChatMessage[],
  foldNotes: boolean,
  notesOpen: boolean,
  taskState?: WorkItemDto['state'],
) {
  if (taskState) {
    const classified = classifyTaskTranscript(messages, taskState)
    const items: TranscriptItem[] = []
    let group: OrcaChatMessage[] | undefined
    for (const slot of slots) {
      const { row } = slot
      if (row.kind === 'run') {
        if (!group) {
          group = []
          items.push({ id: 'execution:' + row.id, kind: 'activity', group })
        }
        for (const call of row.calls) {
          group.push({
            id: `call:${call.id}`, role: 'tool', text: call.input, timestamp: 0, turnId: null, tools: [],
            event: { id: call.id, kind: 'progress', summary: `读取 ${call.input.split('/').pop() || call.input}`, actor: '', occurred_at: '', path: call.input },
          })
        }
        continue
      }
      if (row.kind === 'message') {
        if (classified.liveWorkerIds.has(row.id)) continue
        if (classified.processIds.has(row.id)) {
          // Skip empty thinking-carrier progress shells; the reasoning entry itself is already kept.
          if (row.message.event?.kind === 'progress' && !row.message.event.summary.trim() && row.message.event.thinking) continue
          if (!group) {
            group = []
            items.push({ id: 'execution:' + row.id, kind: 'activity', group })
          }
          group.push(row.message)
          continue
        }
      }
      group = undefined
      if (slot.drawsRow || slot.status) items.push({ id: row.id, kind: 'row', slot })
    }
    return { items, conclusionIds: classified.conclusionIds, liveWorkerIds: classified.liveWorkerIds }
  }
  const routine = activityRows(messages)
  const notes = foldNotes ? messages.filter(m => m.role === 'reasoning' && !m.turnId) : []
  const items: TranscriptItem[] = []
  let group: OrcaChatMessage[] | undefined
  for (const slot of slots) {
    const { row } = slot
    if (slot.drawsRow && row.kind === 'message' && !slot.status && routine.has(row.id)) {
      if (!group) {
        group = []
        items.push({ id: 'execution:' + row.id, kind: 'activity', group })
      }
      group.push(row.message)
      continue
    }
    group = undefined
    if (notes.length && row.kind === 'message' && !row.message.turnId) {
      if (row.id === notes[0]?.id) items.push({ id: 'notes', kind: 'notes', count: notes.length })
      if (!notesOpen && (row.message.role === 'reasoning' || row.message.event?.thinking)) continue
    }
    if (slot.drawsRow || slot.status) items.push({ id: row.id, kind: 'row', slot })
  }
  return { items, conclusionIds: new Set<string>(), liveWorkerIds: new Set<string>() }
}

