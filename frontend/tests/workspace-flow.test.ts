import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { TaskBrief } from '../src/features/mission/TaskBrief'
import { KernelTransport } from '../src/lib/transport'
import { describe, expect, it, vi } from 'vitest'
import type { MessageDto, WorkItemDto } from '../src/contracts/api'
import { INITIAL_STATE } from '../src/lib/store'
import { createChatDrafts } from '../src/features/mission/chatDrafts'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import { parseColumnOrder } from '../src/features/mission/columnOrder'
import { orcaGlobalMessages, orcaDispatchedTasks, orcaDispatchedTurnKeys, orcaTaskMessages, orcaTurnTimings } from '../src/features/mission/orcaChatAdapter'
import { buildOrcaTurnSlots } from '../src/features/mission/orcaTurnSlots'

const at = '2026-12-12T05:00:00Z'
const task: WorkItemDto = {
  id: 't', session_id: 'user:primary', plugin: 'research', priority: 2, goal: '核对样例', access: 'readonly',
  state: 'queued', iteration: 1, repo: null, parent_task_id: null, after_task_id: null, blocker: null,
  next_action: null, latest_result: null, artifacts: [], created_at: at, updated_at: at,
}
const ref = { kind: 'task_ref', task_id: task.id }
function message(role: MessageDto['role'], turn: string, blocks: MessageDto['blocks']): MessageDto {
  return { role, id: role + turn, session_id: task.session_id, channel: 'web', turn_id: turn,
    text: role, status: 'done', blocks, client_message_id: role + turn, created_at: role === 'user' ? at : '2026-12-12T05:00:02Z' }
}

describe('桌面任务流程', () => {
  it('排队时只展示内核声明的执行器与要求，领取后移除节点提示', () => {
    const props = {
      item: task, gates: [], connected: true, transport: new KernelTransport(),
      onOpenExecutors: vi.fn(),
      plugin: { name: task.plugin, version: '1', summary: '', when_to_use: '', requires: ['os=linux'],
        access: 'readonly', executor: 'sample', outputs: [], renderer: '' },
    }
    const queued = renderToStaticMarkup(createElement(TaskBrief, props))
    expect(queued).toContain('执行器 sample · os=linux')
    expect(queued).toContain('查看节点')
    expect(renderToStaticMarkup(createElement(TaskBrief, { ...props, plugin: undefined }))).not.toContain('查看节点')
    expect(renderToStaticMarkup(createElement(TaskBrief, { ...props, item: { ...task, state: 'working' } }))).not.toContain('查看节点')
  })

  it('只显示有内核来源的列，保留用户先前调整的顺序', () => {
    expect(parseColumnOrder('["todo","running","attention","archived","completed"]'))
      .toEqual(['running', 'attention', 'archived', 'completed'])
    const { sections } = buildMissionProjection([task, { ...task, id: 'other', state: 'waiting' }])
    expect(sections.map((s) => s.id)).toEqual(['attention', 'running', 'completed', 'archived'])
    expect(sections[0]?.items[0]?.id).toBe('other')
  })

  it('全局派单保留任务入口，带 task_ref 的追问及回复仅出现在对应任务', () => {
    const messages = [message('user', 'new', []), message('assistant', 'new', [ref]),
      message('user', 'reply', [ref]), message('assistant', 'reply', [ref])]
    const state = { ...INITIAL_STATE, messages, items: [task] }
    expect(orcaGlobalMessages(state).map((m) => m.turnId)).toEqual(['new', 'new'])
    expect([...orcaDispatchedTurnKeys(state)]).toEqual(['new'])
    expect(orcaDispatchedTasks(state, 'new')[0]?.task).toBe(task)
    expect(orcaDispatchedTasks(state, 'reply')).toEqual([])
    expect(orcaTaskMessages({ item: task, events: [], messages }).map((m) => m.turnId)).toEqual(['reply', 'reply'])
  })

  it('有真实思考时折叠已结束回合，保留独立的执行证据', () => {
    const reasoning = { kind: 'reasoning', text: 'fixture', duration_ms: 1200 }
    const messages = [message('user', 'reply', [ref]), message('assistant', 'reply', [reasoning, ref]),
      message('reasoning', 'reply', [reasoning])]
    const events = [{ kind: 'artifact_registered', id: 'report', actor: 'worker', summary: '登记报告', occurred_at: '2026-12-12T05:00:03Z' }]
    const chat = orcaTaskMessages({ item: task, events, messages })
    expect(chat.at(-1)?.tools).toEqual([])
    expect(chat.at(-1)?.event).toEqual(events[0])
    const rows = chat.map((m) => ({ kind: 'message' as const, message: m, id: m.id, turnKey: m.turnId ?? undefined }))
    const draw = (activeTurnId: string | null, expanded: string[]) => buildOrcaTurnSlots({
      rows, timings: orcaTurnTimings({ ...INITIAL_STATE, messages, activeTurnId }, chat), expandedTurnKeys: new Set(expanded),
    }).filter((slot) => slot.drawsRow).map((slot) => slot.row.id)
    expect(draw(null, [])).toEqual(['userreply', 'assistantreply', 'report'])
    expect(draw('reply', [])).toEqual(['userreply', 'reasoning_reply', 'assistantreply', 'report'])
    expect(draw(null, ['reply'])).toEqual(draw('reply', []))
  })

  it('失败保留附件与草稿，进行中不重复提交，不清除其他任务和后续输入', async () => {
    const drafts = createChatDrafts()
    drafts.update('t', { text: '原任务', files: [{ handle: 'file', title: '附件', media_type: 'text/plain', size: 3 }] })
    drafts.update('global', { text: '新任务' })
    await drafts.send('t', async () => { throw new Error('断线') })
    expect(drafts.read('t')).toMatchObject({ error: '断线', text: '原任务' })
    const submit = vi.fn(async () => {})
    const sent = drafts.send('t', submit)
    await drafts.send('t', submit)
    expect(submit).toHaveBeenCalledTimes(1)
    expect(submit).toHaveBeenCalledWith('原任务', ['file'])
    await sent
    expect(drafts.read('t').files).toEqual([])
    drafts.update('t', { text: '继续' })
    const again = drafts.send('t', submit)
    drafts.update('t', { text: '下一条' })
    await again
    expect(drafts.read('t').text).toBe('下一条')
    expect(drafts.read('global').text).toBe('新任务')
  })
})
