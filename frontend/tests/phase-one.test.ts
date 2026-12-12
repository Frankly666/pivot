import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import type { MessageDto, TaskEventDto, WorkItemDto } from '../src/contracts/api'
import { INITIAL_STATE, reduceConsoleState } from '../src/lib/store'
import { indexViews, views } from '../src/registry/plugins'
import { resolveArtifactRenderer } from '../src/registry/renderers'
import { parsePaste } from '../src/plugins/capabilities/definitions'
import { taskFlow } from '../src/features/mission/taskFlowModel'
import { TaskFlow } from '../src/features/mission/TaskFlow'
import { orcaGlobalMessages, orcaTurnTimings, orcaWorkerRows } from '../src/features/mission/orcaChatAdapter'
import { createChatDrafts } from '../src/features/mission/chatDrafts'

const now = '2026-12-12T08:00:00Z'
const item: WorkItemDto = {
  id: 'one', state: 'working', goal: '测试', plugin: 'sample', session_id: 's', access: 'readonly', priority: 1,
  iteration: 1, latest_result: null, blocker: null, next_action: null, artifacts: [], parent_task_id: null,
  after_task_id: null, repo: null, updated_at: now, created_at: now,
}
const event = (id: string, actor: string, kind: string): TaskEventDto => ({ id, actor, kind, occurred_at: now, summary: id })

describe('单卡与消息作用域', () => {
  it('同时间交错领取和完成只归并对应执行节点', () => {
    const events = [event('a', 'w1', 'job_leased'), event('b', 'w2', 'job_leased'), event('c', 'w1', 'completed'),
      event('d', 'w2', 'progress'), event('e', 'w3', 'heartbeat')]
    const model = taskFlow(item, events, Date.parse(now))
    expect(model.rows.map(r => r.lane?.slot)).toEqual([1, 2, 1, 2])
    expect(model.leases.map(r => r.running)).toEqual([false, true])
    expect(model.rows[3]?.tracks.map(l => l.id)).toEqual(['b'])
  })
  it('无租约不造支线，有明确挂载和报警才渲染徽标', () => {
    const render = (events: TaskEventDto[]) => renderToStaticMarkup(createElement(TaskFlow, { item, events, workers: [], connected: false }))
    const base = [event('a','w1','progress')]
    expect(taskFlow(item, base, 0).leases).toEqual([])
    expect(render(base)).not.toContain('探针拦截')
    const html = render([{ ...event('b','w1','job_leased'), equipment: [{ kind: 'skill', slug: 'reading' }] }, event('c','w1','watchdog_blocked')])
    expect(html).toContain('SKILL · reading')
    expect(html).toContain('探针拦截')
  })
  it('任务名册仅接受本卡真实租约', () => {
    const related = { ...item, id: 'two', parent_task_id: item.id }
    expect(orcaWorkerRows({ item, items: [related] })).toEqual([])
  })
  it('请求未完成仍能提交相同内容且不丢新草稿', async () => {
    const drafts = createChatDrafts()
    const submitted: string[] = []
    let release!: () => void
    const pause = new Promise<void>(resolve => { release = resolve })
    function send() {
      drafts.update('one', { text: '相同' })
      return drafts.send('one', async text => { submitted.push(text); await pause })
    }
    const pending = [send(), send()]
    expect(submitted).toEqual(['相同', '相同'])
    drafts.update('one', { text: '新的' })
    release(); await Promise.all(pending)
    expect(drafts.read('one').text).toBe('新的')
  })
  it('待处理消息不显示结算用时，只更新实际消费的回合', () => {
    const msg: MessageDto = { id: 'a', channel: 'web', client_message_id: 'a', turn_id: 't', text: '问题', session_id: 's', role: 'user', status: 'pending', blocks: [], created_at: now }
    const state = { ...INITIAL_STATE, messages: [msg, { ...msg, id: 'b', turn_id: 'other', client_message_id: 'b' }] }
    expect(orcaTurnTimings(state, orcaGlobalMessages(state))).toEqual([])
    const active = reduceConsoleState(state, { type: 'sse', kind: 'turn', payload: { phase: 'start', turn_id: 't' } })
    expect(active.messages.map(m => m.status)).toEqual(['processing', 'pending'])
    const settled = reduceConsoleState(active, { type: 'sse', kind: 'turn', payload: { phase: 'end', turn_id: 't', status: 'done' } })
    expect(settled.messages.map(m => m.status)).toEqual(['done', 'pending'])
  })
})

describe('静态插件与能力边界', () => {
  it('禁止重名，未知类型安全回退', () => {
    const pane = views.settings.find(s => s.id === 'capabilities')!
    expect(pane.group).toBe('workspace')
    expect(() => indexViews([{ settings: pane }, { settings: pane }])).toThrow()
    expect(resolveArtifactRenderer('constructor')).toBe(resolveArtifactRenderer('unknown'))
    expect(resolveArtifactRenderer('text')).not.toBe(resolveArtifactRenderer('unknown'))
  })
  it('单服务 JSON 映射两种类型，仅保留键名', () => {
    expect(parsePaste('{"mcpServers":{"docs":{"url":"https://example.org/mcp"}}}').server.type).toBe('http')
    expect(parsePaste('{"command":"docs","env":{"DOCS_KEY":""}}').server).toMatchObject({ type: 'stdio', env: { DOCS_KEY: '' } })
  })
  it.each(['{"command":"docs","env":{"KEY":"value"}}', '{"url":"https://example.org","headers":{"KEY":"value"}}',
    '{"mcpServers":{"a":{},"b":{}}}', '{"url":"https://example.org/?q=example"}', '{"command":"docs","url":"https://example.org"}'])('拒绝不安全或不明确的定义 %s', json => {
    expect(() => parsePaste(json)).toThrow()
  })
})
