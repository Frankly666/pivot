import { act, useEffect } from 'react'
import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest'
import type { MessageDto, MessageReceiptDto, MessageSubmissionDto, WorkItemDto } from '../src/contracts/api'
import { presentTodo, reconcileTodo, type TodoRecord } from '../src/features/mission/boardTodoData'
import { todoStorage } from '../src/features/mission/boardTodoStorage'
import { useBoardTodos, type BoardTodos } from '../src/features/mission/useBoardTodos'
import { useChatOutbox } from '../src/features/mission/useChatOutbox'
import type { KernelTransport } from '../src/lib/transport'
import { INITIAL_STATE, reduceConsoleState } from '../src/lib/store'
import { mount } from './interactionHarness'

const session = 's1'
const row: TodoRecord = { id: 'draft1', revision: 'r1', text: '核对库存', project: 'A', updatedAt: 1 }
const sent = { ...row, handoff: { clientId: 'm1', taskIds: [] } }
const user: MessageDto = {
  role: 'user', session_id: session, id: 'message', client_message_id: 'm1', turn_id: 't1',
  consumed_by_turn_id: 't1', status: 'done', text: '请核对', channel: 'web', created_at: '', blocks: [],
}
const item = { id: 'task1', session_id: session, repo: 'A', created_by_turn: 't1' } as WorkItemDto
const receipt: MessageReceiptDto = { message_id: 'message', session_id: session, client_message_id: 'm1',
  turn_id: 't1', duplicate: false, status: 'done' }
const project = (messages: MessageDto[], items: WorkItemDto[], ack?: MessageReceiptDto, prev: TodoRecord = sent) =>
  presentTodo({ ...prev, handoff: reconcileTodo(prev, session, messages, items, ack) }, false)

describe('To Do is separate from task state', () => {
  it('never promotes an HTTP ack, an ordinary answer, a cross-session echo or an unrelated task', () => {
    expect(project([], [item], receipt).status).toBe('review')
    expect(project([user], []).status).toBe('review')
    for (const partial of [
      { session_id: 's2' }, { task_id: 'other' }, { role: 'assistant' as const }, { client_message_id: 'another' },
      { blocks: [{ kind: 'task_ref' }] }, { consumed_by_turn_id: null }, { consumed_by_turn_id: undefined },
      { status: 'pending' as const }, { status: 'failed' as const }, { status: 'aborted' as const },
    ]) expect(project([{ ...user, ...partial }], [item]).status).not.toBe('linked')
    for (const partial of [{ session_id: 's2' }, { repo: 'a' }, { repo: null }, { created_by_turn: 't2' }]) {
      expect(project([user], [{ ...item, ...partial }]).taskIds).toEqual([])
    }
  })
  it('coalesces repeated real cards, preserves late/rolling-window evidence and marks both sides of a batch for review', () => {
    const handoff = reconcileTodo(sent, session, [user], [item, item])
    expect(project([], [{ ...item, id: 'task2' }], undefined, { ...sent, handoff })).toMatchObject({
      status: 'linked', taskIds: ['task1', 'task2'], text: row.text,
    })
    const follower = { ...user, id: 'other', client_message_id: 'm2', turn_id: 't2' }
    expect(project([user, follower], [item])).toMatchObject({ status: 'review', taskIds: ['task1'] })
    expect(project([{ ...follower, client_message_id: 'm1' }], [item]).status).toBe('review')
    const active = { ...sent, handoff: { ...sent.handoff, status: 'processing' as const, turnId: 't1' } }
    expect(reconcileTodo(active, session, [{ ...user, status: 'pending' }], [])?.status).toBe('processing')
  })
  it('stamps every snapshot, not SSE replays, including empty sessions', () => {
    const snapshot = { ...INITIAL_STATE, sessionId: session }
    const one = reduceConsoleState(INITIAL_STATE, { type: 'snapshot', snapshot })
    const echo = reduceConsoleState(one, { type: 'sse', kind: 'task', payload: { task: item } })
    expect(echo).toMatchObject({ sessionId: session, snapshotRevision: 1 })
    expect(reduceConsoleState(echo, { type: 'snapshot', snapshot }).snapshotRevision).toBe(2)
  })
})

describe('browser-scoped To Do drafts', () => {
  let data: Record<string, string>
  const write = vi.fn((key: string, value: string) => { data[key] = value })
  beforeEach(() => {
    data = {}
    vi.stubGlobal('window', { ...window, localStorage: Object.assign(data,
      { getItem: (key: string) => data[key] ?? null, setItem: write, removeItem: (key: string) => { delete data[key] } }) })
  })
  afterEach(() => vi.unstubAllGlobals())
  it('isolates deployment + session, detects stale edit/delete, restores other cards after a corrupt record', () => {
    const first = todoStorage(session, '/p/')
    expect(first.write(undefined, row)).toBe(true)
    expect(todoStorage(session, '/x/').read().records).toEqual([])
    expect(todoStorage('s2', '/p/').read().records).toEqual([])
    const second = todoStorage(session, '/p/')
    const old = first.read().records[0]
    expect(second.write(old, { ...old, text: '保留这份' })).toBe(true)
    expect(first.write(old, { ...old, text: '过期更新' })).toBe(false)
    expect(first.write(old, undefined)).toBe(false)
    expect(first.read().records[0].text).toBe('保留这份')
    const key = Object.keys(data).find(k => k.startsWith('pivot2:todo:v1:'))!
    data[key + 'broken'] = '{'
    const restored = todoStorage(session, '/p/').read()
    expect(restored.records).toHaveLength(1)
    expect(restored.error).toContain('无法读取')
    expect(data[key + 'broken']).toBe('{')
  })
  it('rejects quota errors and oversize or blank drafts without pretending to save', () => {
    const store = todoStorage(session)
    for (const text of [' ', '字'.repeat(4001)]) expect(store.write(undefined, { ...row, text })).toBe(false)
    write.mockImplementationOnce(() => { throw new Error('full') })
    expect(store.write(undefined, row)).toBe(false)
    expect(store.read()).toMatchObject({ records: [], error: expect.stringContaining('未保存') })
    expect(todoStorage().write(undefined, row)).toBe(false)
  })

  it('scopes model and priority to each note and never reopens one on a late preference write', async () => {
    let todos!: BoardTodos
    function Test() {
      todos = useBoardTodos({ sessionId: session, project: null, searchQuery: '', items: [], messages: [], openComposer: vi.fn() })
      return null
    }
    const view = await mount(<Test />)
    try {
      await act(async () => { todos.create('A'); todos.create('B') })
      const [a, b] = todos.rows
      await act(async () => { todos.handoff(a.id) })
      const first = todos.composer!
      await act(async () => { first.change({ model: 'workbuddy/hy4std' }); first.change({ priority: 0 }) })
      await act(async () => { todos.composer!.release() })
      await act(async () => { todos.handoff(b.id) })
      expect(todos.composer?.priority).toBeUndefined()
      expect(todos.composer?.model).toBe('')
      await act(async () => { todos.composer!.change({ priority: 1 }); first.change({ modelError: '稍后重试' }) })
      expect(todos.composer).toMatchObject({ priority: 1, model: '', modelError: '' })
      await act(async () => { todos.composer!.release() })
      await act(async () => { todos.handoff(a.id) })
      expect(todos.composer).toMatchObject({ priority: 0, model: 'workbuddy/hy4std', modelError: '稍后重试' })
      expect(JSON.stringify(data)).not.toMatch(/hy4std|稍后重试|priority/)
    } finally { await view.unmount() }
  })
  it('only submits on explicit send; preserves edits, immutable retries and links after reload', async () => {
    const send = vi.fn(async (request: MessageSubmissionDto) => ({ ...receipt,
      status: 'pending' as const, client_message_id: request.client_message_id }))
    send.mockRejectedValueOnce(new Error('offline'))
    const open = vi.fn()
    const empty: never[] = []
    const transport = { fetchMessages: async () => [] } as unknown as KernelTransport
    let todos!: BoardTodos
    let box!: ReturnType<typeof useChatOutbox>
    function Test({ repo = 'A', messages = empty, items = empty }:
      { repo?: string; messages?: MessageDto[]; items?: WorkItemDto[] }) {
      todos = useBoardTodos({ sessionId: session, project: repo, searchQuery: '', items, messages, openComposer: open })
      box = useChatOutbox(messages, transport, send, vi.fn(), true, null)
      const { observe } = todos
      const { entries } = box
      useEffect(() => observe(messages, entries), [observe, messages, entries])
      return <>{box.render(null)}</>
    }
    const view = await mount(<Test />, { settle: false })
    try {
      await act(async () => {
        expect(todos.create('事项')).toBe(true)
        expect(todos.create(' 事项 ')).toBe(false)
      })
      const { id, revision } = todos.rows[0]
      await view.rerender(<Test repo="B" />)
      expect(todos.rows).toHaveLength(0)
      expect(todos.handoff(id)).toBe(false)
      await view.rerender(<Test />)
      await act(async () => { expect(todos.update(id, '核对库存', revision)).toBe(true) })
      await act(async () => { expect(todos.remove(id, revision)).toBe(false) })
      await act(async () => { box.priority.onChange(3) })
      await act(async () => { expect(todos.handoff(id)).toBe(true) })
      expect(todos.composer?.priority).toBeUndefined()
      await act(async () => { todos.composer!.change({ priority: 0, model: 'workbuddy/hy4std' }) })
      const editor = todos.composer!
      expect(editor.drafts.read('global').text).toBe('核对库存')
      editor.drafts.update('global', { text: '新发消息', files: [{ title: '资料', size: 4, media_type: 'text/plain', handle: 'opaque-file' }] })
      await act(async () => { editor.release() })
      await act(async () => { todos.handoff(id); todos.handoff(id) })
      expect(todos.composer?.drafts.read('global').text).toBe('新发消息')
      expect(todos.rows[0].text).toBe('核对库存')
      expect(send).not.toHaveBeenCalled()
      expect(todos.composer).toMatchObject({ priority: 0, model: 'workbuddy/hy4std' })
      write.mockImplementationOnce(() => { throw new Error('quota') })
      await act(async () => {
        await editor.drafts.send('global', (text, handles) => box.submit(null, text, handles, todos.composer!.model, todos.composer))
      })
      expect(send).not.toHaveBeenCalled()
      expect(box.priority.value).toBe(3)
      expect(todos.composer).toMatchObject({ priority: 0, model: 'workbuddy/hy4std' })
      expect(todos.composer?.drafts.read('global')).toMatchObject({
        text: '新发消息', files: [{ handle: 'opaque-file' }], error: expect.stringContaining('未保存'),
      })
      await act(async () => {
        await editor.drafts.send('global', (text, handles) => box.submit(null, text, handles, todos.composer!.model, todos.composer))
      })
      const packet = send.mock.calls[0]![0]
      expect(packet).toMatchObject({ text: '新发消息', priority: 0, task_ref: null, worker_model: 'workbuddy/hy4std',
        attachments: [{ handle: 'opaque-file' }] })
      expect(JSON.stringify(data)).not.toMatch(/新发消息|opaque-file|hy4std/)
      expect(todos.rows[0]).toMatchObject({ status: 'unknown', locked: true, canHandoff: false })
      expect(todos.handoff(id)).toBe(false)
      await act(async () => {
        const retry = view.host.querySelectorAll('button').find(button => button.textContent === '重试')!
        retry.dispatch('click'); retry.dispatch('click')
      })
      expect(send.mock.calls).toEqual([[packet], [packet]])
      expect(box.priority.value).toBe(3)
      expect(todos.rows[0].status).toBe('received')
      const echo = { ...user, client_message_id: packet.client_message_id }
      await view.rerender(<Test messages={[echo]} />)
      expect(todos.rows[0].status).toBe('review')
      await view.rerender(<Test messages={[echo]} items={[item]} />)
      expect(todos.rows).toHaveLength(0)
      expect(todos.handedOff[0]).toMatchObject({ status: 'linked', taskIds: ['task1'], text: '核对库存' })
    } finally { await view.unmount() }
    const restored = await mount(<Test />)
    try {
      expect(todos.handedOff).toHaveLength(1)
      const old = todos.handedOff[0]
      await act(async () => { expect(todos.remove(old.id, old.revision)).toBe(true) })
      expect(todos.handedOff).toHaveLength(0)
      expect(send).toHaveBeenCalledTimes(2)
    } finally { await restored.unmount() }
  })
})
