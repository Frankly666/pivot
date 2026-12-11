/* P0 dialog-orca · the whole right sidebar is Orca's chat dialog.
 *
 * Three layers (task spec):
 *  1. global Super Agent conversation — ConsoleState.messages (task_ref:null),
 *     SSE `turn` timing / `task` dispatch, composer at the dock's end.
 *  2. clicking a card opens that task's OWN Orca chat (TaskDetailDto.events/gates
 *     + task-bound messages), reusing the same Surface/Dock/Viewport/Footer.
 *  3. workers appearing inside a task's chat use Orca's worker chip, roster and
 *     subagent sheet (WorkerDockPill / GroupedRows / NativeChatSubagentSheet).
 *
 * Data comes only from orcaChatAdapter.ts (Pivot2 kernel events). No Orca host
 * RPC, no journal, no invented fields. Orca component provenance is listed in
 * OrcaChatTranscript.tsx and CHECKLIST.md.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { MessageSubmissionDto, TaskDetailDto, WorkItemDto } from '../../contracts/api'
import type { ConsoleState } from '../../lib/store'
import type { KernelTransport } from '../../lib/transport'
import { uid } from '../../lib/ids'
import { OrcaChatView } from './OrcaChatTranscript'
import {
  orcaGlobalMessages, orcaTaskMessages, orcaTurnTimings,
  orcaWorkerRows,
} from './orcaChatAdapter'
import { orcaDispatchedTasks, orcaDispatchedTurnKeys } from './orcaChatAdapter'
import { subscribeGlobalDispatch, subscribeGlobalSeed, takeGlobalSeed } from './globalDispatch'

export interface OrcaChatHostProps {
  readonly state: ConsoleState
  readonly transport: KernelTransport
  readonly onSend: (submission: MessageSubmissionDto) => Promise<unknown>
  readonly onClose: () => void
  readonly onStop?: () => void
  /** The card the board selected; null = global Super Agent conversation. */
  readonly selectedItem: WorkItemDto | null
  readonly onClearSelection: () => void
  readonly children: React.ReactNode
  readonly layout?: 'float' | 'dock'
}

/** Multica issue-peek.tsx dock geometry (already shipped in GlobalSuperAgentDrawer):
 * the content yields the docked panel's width with marginRight; the panel keeps
 * its host width, and the Orca chat fills that panel. No new shell/skin. */
export function OrcaChatHost({
  state, transport, onSend, onClose, onStop, selectedItem, onClearSelection, children,
}: OrcaChatHostProps) {
  const [globalOpen, setGlobalOpen] = useState(true)
  const [seed, setSeed] = useState<string | null>(null)
  const [detail, setDetail] = useState<TaskDetailDto | null>(null)
  const rootRef = useRef<HTMLDivElement>(null)

  useEffect(() => subscribeGlobalDispatch(() => { setGlobalOpen(true); onClearSelection() }), [onClearSelection])
  useEffect(() => subscribeGlobalSeed((text) => setSeed(text)), [])
  useEffect(() => { const text = takeGlobalSeed(); if (text) setSeed(text) }, [])

  // Layer 2: the task's own kernel detail, re-read on SSE task pushes (updated_at).
  const detailKey = selectedItem
    ? `${selectedItem.id}|${selectedItem.updated_at}|${selectedItem.state}|${selectedItem.iteration}`
    : ''
  const loadedFor = useRef<string | null>(null)
  useEffect(() => {
    if (!selectedItem) { setDetail(null); loadedFor.current = null; return }
    const controller = new AbortController()
    let active = true
    if (loadedFor.current !== selectedItem.id) setDetail(null)
    void transport.fetchTaskDetail(selectedItem.id, controller.signal)
      .then((next) => {
        if (!active) return
        loadedFor.current = selectedItem.id
        setDetail(next)
      })
      .catch(() => { if (active) setDetail(null) })
    return () => { active = false; controller.abort() }
  }, [transport, selectedItem, detailKey])

  const globalMessages = useMemo(() => orcaGlobalMessages(state), [state.messages])
  const timings = useMemo(() => orcaTurnTimings(state), [state.messages, state.activeTurnId, state.lastTurnStatus])
  const dispatchedTurnKeys = useMemo(() => orcaDispatchedTurnKeys(state), [state.messages])
  const working = state.activeTurnId !== null

  const taskMessages = useMemo(() => selectedItem && detail ? orcaTaskMessages({
    item: selectedItem,
    events: detail.events,
    gates: detail.gates,
    messages: state.messages,
  }) : [], [selectedItem, detail, state.messages])

  const workerGroups = useMemo(() => {
    if (!selectedItem) return []
    const groups = orcaWorkerRows({ item: selectedItem, items: state.items, workers: state.workers, events: detail?.events })
    // Orca's subagent sheet shows a SECOND message list. Pivot2 has no
    // WorkerDockSnapshot/journal, so each roster row's own conversation is
    // projected from that row's real kernel task detail/messages only.
    return groups.map((group) => ({
      ...group,
      rows: group.rows.map((row) => ({
        ...row,
        transcript: row.taskId === selectedItem.id
          ? taskMessages
          : orcaTaskMessages({
            item: state.items.find((candidate) => candidate.id === row.taskId) ?? selectedItem,
            events: row.taskId === selectedItem.id ? detail?.events ?? [] : [],
            gates: row.taskId === selectedItem.id ? detail?.gates ?? [] : [],
            messages: state.messages,
          }),
      })),
    }))
  }, [selectedItem, state.items, state.workers, state.messages, detail, taskMessages])

  const submit = useCallback((text: string) => onSend({
    client_message_id: `sa62-${uid('msg')}`,
    text,
    task_ref: selectedItem?.id ?? null,
    attachments: [],
  }), [onSend, selectedItem])

  const close = useCallback(() => {
    if (selectedItem) onClearSelection()
    else { setGlobalOpen(false); onClose() }
  }, [selectedItem, onClearSelection, onClose])

  const title = selectedItem
    ? selectedItem.goal
    : 'Super Agent · 全局对话'

  const messages = selectedItem ? taskMessages : globalMessages

  return (
    <div ref={rootRef} data-peek-open={selectedItem || globalOpen ? '' : undefined} data-peek-layout="dock"
      style={{ '--issue-peek-width': '520px', '--issue-peek-dock-width': '816px',
        '--issue-peek-dock-render-width': 'min(var(--issue-peek-dock-width), calc(100% - 360px))' } as React.CSSProperties}
      className="group/peek flex min-h-0 flex-1 flex-row">
      <div data-peek-content=""
        className="flex min-h-0 min-w-0 flex-1 flex-col transition-[margin] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none"
        style={{ marginRight: selectedItem || globalOpen ? 'min(var(--issue-peek-dock-width), calc(100% - 360px))' : 0 }}>
        {children}
      </div>
      {selectedItem || globalOpen ? (
        <aside data-orca-chat-panel="" data-right-drawer={selectedItem ? 'task' : 'global'}
          className="absolute z-30 flex flex-col [-webkit-app-region:no-drag] right-2 top-2 w-[min(var(--issue-peek-width),calc(100%-1rem))] overflow-hidden rounded-xl bg-background shadow-[var(--floating-shadow)] ring-1 ring-floating-border above-chat-launcher"
          style={{ width: 'var(--issue-peek-dock-render-width)', bottom: '8px' }}
          role="dialog" aria-modal="false" aria-label={title}>
          <OrcaChatView
            title={title}
            memoryKey={selectedItem ? `task:${selectedItem.id}` : 'global'}
            messages={messages}
            timings={selectedItem ? [] : timings}
            working={!selectedItem && working}
            workerGroups={workerGroups}
            dispatchedTasks={selectedItem ? null : (turnId: string) => orcaDispatchedTasks(state, turnId)}
            dispatchedTurnKeys={selectedItem ? undefined : dispatchedTurnKeys}
            onSend={submit}
            onStop={onStop}
            onClose={close}
            seed={selectedItem ? null : seed}
          />
        </aside>
      ) : null}
    </div>
  )
}
