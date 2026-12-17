import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react'
import type { MessageDto, TaskPriority, WorkItemDto } from '../../contracts/api'
import { createClientMessageId } from '../../lib/submissions'
import { createChatDrafts } from './chatDrafts'
import { presentTodo, reconcileTodo, type BoardTodo, type Delivery, type TodoRecord } from './boardTodoData'
import { todoStorage } from './boardTodoStorage'
export type { BoardTodo } from './boardTodoData'

interface Props {
  sessionId?: string
  project: string | null
  searchQuery: string
  items: readonly WorkItemDto[]
  messages: readonly MessageDto[]
  openComposer: () => void
}
interface DraftOptions {
  priority?: TaskPriority
  model: string
  modelError: string
}
interface Editor extends DraftOptions {
  source: TodoRecord
  drafts: ReturnType<typeof createChatDrafts>
}

export interface BoardTodos {
  rows: readonly BoardTodo[]
  handedOff: readonly BoardTodo[]
  ready: boolean
  error: string
  create(text: string): boolean
  update(id: string, text: string, revision?: string): boolean
  remove(id: string, revision?: string): boolean
  handoff(id: string): boolean
  composer?: Editor & { release(): void; prepare(): string; change(options: Partial<DraftOptions>): void }
  observe(rows: readonly MessageDto[], deliveries: readonly Delivery[]): void
}

export function useBoardTodos({ sessionId, project, searchQuery, items, messages, openComposer }: Props): BoardTodos {
  const store = useMemo(() => todoStorage(sessionId), [sessionId])
  const { records, error } = useSyncExternalStore(store.subscribe, store.read, store.read)
  // Each editor uses the ordinary global composer, but NOT its draft object.
  // Returning to an unsent note restores any in-memory edits and uploads.
  const editors = useMemo(() => new Map<string, Editor>(), [store])
  const [active, activate] = useState<Editor>()
  const current = active && editors.get(active.source.id) === active ? active : undefined
  const [pending, setPending] = useState<readonly Delivery[]>([])
  const reconcile = useCallback((history: readonly MessageDto[], entries: readonly Delivery[]) => {
    if (!sessionId) return
    for (const record of store.read().records) {
      if (!record.handoff) continue
      const entry = entries.find(e => e.request.client_message_id === record.handoff!.clientId)
      const next = reconcileTodo(record, sessionId, history, items, entry?.receipt)
      if (JSON.stringify(next) !== JSON.stringify(record.handoff)) store.write(record, { ...record, handoff: next })
    }
  }, [sessionId, items, store])
  useEffect(() => reconcile(messages, []), [messages, records, reconcile])
  const observe = useCallback((history: readonly MessageDto[], entries: readonly Delivery[]) => {
    setPending(entries)
    reconcile(history, entries)
  }, [reconcile])

  const visible = (row: TodoRecord) => !project || row.project === project
  const find = (id: string) => store.read().records.find(row => row.id === id && visible(row))
  const present = (row: TodoRecord) => presentTodo(row, current?.source.id === row.id,
    row.handoff && pending.find(entry => entry.request.client_message_id === row.handoff!.clientId))
  const query = searchQuery.trim().toLowerCase()
  const filtered = records.filter(row => visible(row) && (!query ||
    (row.text + ' ' + (row.project ?? '')).toLowerCase().includes(query)))
    .sort((a, b) => b.updatedAt - a.updatedAt || a.id.localeCompare(b.id)).map(present)
  function save(previous: TodoRecord | undefined, value: string) {
    const text = value.trim()
    const scope = previous ? previous.project : project
    if (previous && text === previous.text) return true
    if (store.read().records.some(row => row.project === scope && row.text === text && present(row).status !== 'linked')) {
      return store.fail('此项目已有相同待办')
    }
    const id = previous?.id ?? createClientMessageId()
    const saved = store.write(previous, { id, project: scope, text, updatedAt: Date.now(), revision: id })
    if (saved) editors.delete(id)
    return saved
  }

  return {
    ready: !!sessionId, error, observe,
    rows: filtered.filter(row => row.status !== 'linked'),
    handedOff: filtered.filter(row => row.status === 'linked'),
    create: text => save(undefined, text),
    update(id, text, revision) {
      const row = find(id)
      if (!row || (revision && revision !== row.revision)) return store.fail('待办已更改，请核对后再编辑')
      return !present(row).locked && save(row, text)
    },
    remove(id, revision) {
      const row = find(id)
      if (!row || (revision && revision !== row.revision)) return store.fail('待办已更改，请核对后再删除')
      if (present(row).locked || !store.write(row, undefined)) return false
      editors.delete(id)
      return true
    },
    handoff(id) {
      const row = find(id)
      if (!row || !present(row).canHandoff) return false
      if (current && current.source.id !== id) return store.fail('请先返回原草稿，再交接其他待办')
      if (editors.get(id)?.source.revision !== row.revision) {
        const drafts = createChatDrafts()
        drafts.update('global', { text: row.text })
        editors.set(id, { drafts, source: row, model: '', modelError: '' })
      }
      activate(editors.get(id))
      openComposer()
      return true
    },
    composer: current && {
      ...current,
      release: () => activate(undefined),
      change(options) {
        // A preference write can settle after switching back to another draft.
        // Update only the editor that requested it, without reopening it.
        const id = current.source.id
        const editor = editors.get(id)
        if (editor?.drafts !== current.drafts) return
        const next = { ...editor, ...options }
        editors.set(id, next)
        activate(selected => selected === editor ? next : selected)
      },
      prepare() {
        // Called only by the composer's explicit send. A revision freezes the
        // same idempotency key even for two tabs racing on the same note.
        const row = current.source
        const handoff = { clientId: row.revision, taskIds: [] }
        if (!store.write(row, { ...row, handoff })) throw new Error(store.read().error)
        editors.delete(row.id)
        activate(undefined)
        return handoff.clientId
      },
    },
  }
}
