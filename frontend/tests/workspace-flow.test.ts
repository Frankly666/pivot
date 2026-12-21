import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MantineProvider } from '@mantine/core'
import { QuickDispatch } from '../src/features/mission/QuickDispatch'
import { TaskBrief } from '../src/features/mission/TaskBrief'
import { TaskFlow } from '../src/features/mission/TaskFlow'
import { nodeHint, taskFlow } from '../src/features/mission/taskFlowModel'
import { AgentRow } from '../src/features/settings/AgentRow'
import { KernelTransport } from '../src/lib/transport'
import { pivotTheme } from '../src/theme/pivotTheme'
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

  it('本地待办与内核桶独立，恢复之前调整的轨道顺序', () => {
    expect(parseColumnOrder('["todo","running","attention","archived","completed"]'))
      .toEqual(['todo', 'running', 'attention', 'completed'])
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

  it('左下角快捷输入框在线时隐藏空闲提示，断线时展示等待提示', () => {
    const online = renderToStaticMarkup(createElement(QuickDispatch, {
      connected: true, send: vi.fn(async () => undefined), onSent: vi.fn(),
    }))
    expect(online).toContain('aria-label="快捷输入"')
    expect(online).not.toContain('quick-dispatch__status')
    expect(online).not.toContain('回车派发任务')
    expect(online).toContain('disabled=""')
    const offline = renderToStaticMarkup(createElement(QuickDispatch, {
      connected: false, send: vi.fn(async () => undefined), onSent: vi.fn(),
    }))
    expect(offline).toContain('等待重新连接')
  })

  it('执行器行展开后展示模型、参数与接入提示，停用时禁用接入并提示原因', () => {
    const transport = new KernelTransport()
    const baseProfile = {
      model: 'workbuddy/hy4std', fallback_model: 'workbuddy/hy4flash',
      allowed_access: ['readonly'], max_concurrent: 2, timeout_s: 900,
      effort: 'high', heartbeat_interval_s: 5, enabled: true,
    }
    const expanded = renderToStaticMarkup(createElement(MantineProvider, { theme: pivotTheme, env: 'test' },
      createElement(AgentRow, {
        id: 'codex', initial: baseProfile, models: ['workbuddy/hy4std', 'workbuddy/hy4flash'],
        transport, connected: true, onlineNodes: 1, open: true, onToggle: vi.fn(),
        detection: { adapter: true, remote: true, status: '已上报' },
      }),
    ))
    expect(expanded).toContain('Codex')
    expect(expanded).toContain('已上报')
    expect(expanded).toContain('在线')
    expect(expanded).toContain('1 台设备在线')
    expect(expanded).toContain('思考强度 高 · 并发 2 · 超时 900s')
    expect(expanded).toContain('任务权限 · 只读')
    expect(expanded).toContain('接入执行节点')
    expect(expanded).toContain('通过下方入口')

    const bundled = renderToStaticMarkup(createElement(MantineProvider, { theme: pivotTheme, env: 'test' },
      createElement(AgentRow, {
        id: 'claude-code', initial: baseProfile, models: ['workbuddy/hy4std'],
        transport, connected: true, open: true, onToggle: vi.fn(),
        detection: { adapter: true, remote: false, status: '已安装', installed: true, managedSetup: true },
      }),
    ))
    expect(bundled).toContain('接入执行节点')

    const disabled = renderToStaticMarkup(createElement(MantineProvider, { theme: pivotTheme, env: 'test' },
      createElement(AgentRow, {
        id: 'claude-code', initial: { ...baseProfile, enabled: false }, models: ['workbuddy/hy4std'],
        transport, connected: true, open: true, onToggle: vi.fn(),
        detection: { adapter: true, remote: false, status: '已安装', installed: true, managedSetup: true },
      }),
    ))
    expect(disabled).toContain('已停用')
    expect(disabled).toContain('启用该执行器后，可进行本机配置或生成远程接入说明。')

    const preset = renderToStaticMarkup(createElement(MantineProvider, { theme: pivotTheme, env: 'test' },
      createElement(AgentRow, {
        id: 'pi', initial: { ...baseProfile, enabled: false }, models: ['workbuddy/hy4std'],
        transport, connected: true, open: true, onToggle: vi.fn(),
      }),
    ))
    expect(preset).toContain('已停用')
    expect(preset).toContain('可保存预设')
    expect(preset).not.toContain('可进行本机配置')
  })

  it('任务流程线按真实租约与进度事件构建泳道，排队时给出具体缺口原因', () => {
    const now = Date.parse('2026-12-12T05:01:00Z')
    const plugin = {
      name: 'research', version: '1', summary: '', when_to_use: '', requires: ['os=linux'],
      access: 'readonly' as const, executor: 'claude-code', outputs: [], renderer: '',
    }
    const macWorker = {
      id: 'w_mac', name: '本地 Mac', capacity: 1, revoked: false, paused: false,
      last_seen_at: '2026-12-12T05:00:55Z',
      labels: { os: 'mac', 'executor:claude-code': '2.1', readonly_only: true },
    }
    expect(nodeHint(plugin, [macWorker], now)).toContain('需要 Linux')

    const linuxWorker = { ...macWorker, id: 'w_lin', name: '本机 Linux', labels: { ...macWorker.labels, os: 'linux' } }
    expect(nodeHint(plugin, [linuxWorker], now)).toBe('等待可用节点领取')

    const events = [
      { id: 'e1', kind: 'task_created', actor: 'router', summary: '创建任务', occurred_at: '2026-12-12T05:00:00Z' },
      { id: 'e2', kind: 'job_leased', actor: 'w_lin', summary: 'Worker 本机 Linux 已领取任务', occurred_at: '2026-12-12T05:00:04Z' },
      { id: 'e3', kind: 'progress', actor: 'w_lin', summary: '读取资料', occurred_at: '2026-12-12T05:00:10Z' },
      { id: 'e4', kind: 'progress', actor: 'w_lin', summary: '结论文本', occurred_at: '2026-12-12T05:00:30Z' },
      { id: 'e5', kind: 'completed', actor: 'w_lin', summary: '结论文本', occurred_at: '2026-12-12T05:00:30Z' },
    ]
    const doneTask = { ...task, state: 'done' as const, updated_at: '2026-12-12T05:00:30Z' }
    const flow = taskFlow(doneTask, events, now)
    expect(flow.leases).toHaveLength(1)
    expect(flow.leases[0]?.release).toBe('e5')
    expect(flow.leases[0]!.end! - flow.leases[0]!.start).toBe(26000)
    expect(flow.entries.map((event) => event.id)).toEqual(['e1', 'e2', 'e3', 'e5'])

    const html = renderToStaticMarkup(createElement(TaskFlow, {
      item: doneTask, events, workers: [linuxWorker], connected: true,
    }))
    expect(html).toContain('执行流程')
    expect(html).toContain('本机 Linux')
    expect(html).toContain('4 步')
  })
})
