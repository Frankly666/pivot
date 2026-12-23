import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { TaskEventDto, WorkItemDto } from '../src/contracts/api'
import { displaySummary } from '../src/features/mission/summaryText'
import { globalDrawerEscape } from '../src/features/mission/taskDrawerKeyboard'
import { TaskFlow } from '../src/features/mission/TaskFlow'
import { OrcaMessageRow } from '../src/features/mission/OrcaMessageRow'
import { eventLabel } from '../src/lib/labels'

describe('displaySummary 门禁与监控文案', () => {
  it.each([
    ['门禁已处理: answer', '门禁已处理：已答复'],
    ['门禁已处理：approve', '门禁已处理：已批准'],
    ['门禁已处理:reject', '门禁已处理：已拒绝'],
    ['门禁已处理: accept', '门禁已处理：已采纳'],
    ['门禁已处理: rework，请补测', '门禁已处理：已要求返工，请补测'],
    ['门禁已处理：cancel', '门禁已处理：已取消'],
    ['门禁已处理: dismiss', '门禁已处理：已忽略'],
    ['门禁已处理: stop', '门禁已处理：已停止'],
    ['门禁已处理: continue', '门禁已处理：继续执行'],
    ['watchdog:scope', '检测到执行范围偏移'],
    ['answer', '已回答'],
    ['done', '已完成'],
  ])('将 %s 规范化为 %s 且幂等', (input, expected) => {
    expect(displaySummary(input)).toBe(expected)
    expect(displaySummary(expected)).toBe(expected)
  })

  it('不误伤未知决策或部分前缀', () => {
    expect(displaySummary('门禁已处理: answer_extra')).toBe('门禁已处理: answer_extra')
    expect(displaySummary('门禁已处理: unknown')).toBe('门禁已处理: unknown')
  })
})

describe('globalDrawerEscape 全局对话 Escape 规则', () => {
  class StubElement {
    constructor(
      readonly selectors: Record<string, StubElement | null> = {},
      readonly rectCount = 1,
    ) {}
    closest(selector: string) { return this.selectors[selector] ?? null }
    getClientRects() { return Array.from({ length: this.rectCount }, () => ({})) }
  }
  const prevElement = (globalThis as { Element?: unknown }).Element
  const prevGetComputedStyle = (globalThis as { getComputedStyle?: unknown }).getComputedStyle
  afterEach(() => {
    ;(globalThis as { Element?: unknown }).Element = prevElement
    ;(globalThis as { getComputedStyle?: unknown }).getComputedStyle = prevGetComputedStyle
  })

  function setup(overlays: StubElement[] = []) {
    ;(globalThis as { Element?: unknown }).Element = StubElement
    ;(globalThis as { getComputedStyle?: unknown }).getComputedStyle = () => ({ visibility: 'visible' })
    const drawer = new StubElement()
    const doc = { querySelectorAll: vi.fn(() => overlays) }
    const workspace = { ownerDocument: doc }
    return { workspace: workspace as unknown as HTMLElement, drawer: drawer as unknown as HTMLElement, rawDrawer: drawer }
  }

  const keyEvent = (target: unknown, init: Partial<KeyboardEvent> = {}) => ({
    key: 'Escape', defaultPrevented: false, repeat: false, isComposing: false, keyCode: 27, target, ...init,
  } as unknown as KeyboardEvent)

  it('焦点在抽屉外或 body 时允许关闭全局对话', () => {
    const { workspace, drawer } = setup()
    expect(globalDrawerEscape(keyEvent(new StubElement()), workspace, drawer)).toBe(true)
    expect(globalDrawerEscape(keyEvent(null), workspace, drawer)).toBe(true)
  })

  it('尊重 defaultPrevented、输入法组合键、重复按键', () => {
    const { workspace, drawer } = setup()
    expect(globalDrawerEscape(keyEvent(new StubElement(), { defaultPrevented: true }), workspace, drawer)).toBe(false)
    expect(globalDrawerEscape(keyEvent(new StubElement(), { isComposing: true }), workspace, drawer)).toBe(false)
    expect(globalDrawerEscape(keyEvent(new StubElement(), { keyCode: 229 }), workspace, drawer)).toBe(false)
    expect(globalDrawerEscape(keyEvent(new StubElement(), { repeat: true }), workspace, drawer)).toBe(false)
  })

  it('当终端、内层对话框或浮层可见时优先交给内层处理', () => {
    const innerDialog = new StubElement()
    const terminalTarget = new StubElement({ '[data-takeover-terminal]': new StubElement() })
    const innerTarget = new StubElement({
      ':is([role="dialog"], [role="alertdialog"], [role="menu"], [role="listbox"], dialog[open], :popover-open)': innerDialog,
    })
    const s1 = setup()
    expect(globalDrawerEscape(keyEvent(terminalTarget), s1.workspace, s1.drawer)).toBe(false)
    expect(globalDrawerEscape(keyEvent(innerTarget), s1.workspace, s1.drawer)).toBe(false)
    const s2 = setup([innerDialog])
    expect(globalDrawerEscape(keyEvent(new StubElement()), s2.workspace, s2.drawer)).toBe(false)
    const s3 = setup()
    ;(s3.workspace.ownerDocument.querySelectorAll as ReturnType<typeof vi.fn>).mockReturnValue([s3.rawDrawer])
    expect(globalDrawerEscape(keyEvent(new StubElement()), s3.workspace, s3.drawer)).toBe(true)
  })
})

describe('TaskFlow 节点克制着色', () => {
  const at = '2026-12-13T12:00:00Z'
  const item: WorkItemDto = {
    id: 'flow-t', session_id: 's', plugin: 'sample', priority: 2, goal: '流程检查', access: 'worktree',
    state: 'working', iteration: 1, repo: null, parent_task_id: null, after_task_id: null,
    blocker: null, next_action: null, latest_result: null, artifacts: [], created_at: at, updated_at: at,
    active_job: { job_id: 'j1', worker_id: 'w1', worker_name: '节点一', job_state: 'leased',
      executor: 'sample', started_at: at, completed_at: null, attempts: 1, fencing_token: 1 },
  }
  const events: TaskEventDto[] = [
    { id: 'e1', kind: 'job_leased', actor: 'w1', job_id: 'j1', summary: 'Worker 节点一 已领取任务', occurred_at: at },
    { id: 'e2', kind: 'progress', actor: 'w1', job_id: 'j1', summary: '执行中步骤', occurred_at: at },
    { id: 'e3', kind: 'watchdog_alert', actor: 'w1', job_id: 'j1', summary: 'watchdog:scope', occurred_at: at },
    { id: 'e4', kind: 'completed', actor: 'w1', job_id: 'j1', summary: '已完成', occurred_at: at },
  ]

  it('常规进度步骤为中性圆点，语义色仅保留给活跃租约、完成与告警', () => {
    const activeHtml = renderToStaticMarkup(<TaskFlow item={item} events={events.slice(0, 2)} workers={[]} connected />)
    expect(activeHtml).toContain('data-node-tone="active"')
    expect(activeHtml).toMatch(/data-node-tone="neutral"[^>]*data-routine="true"/)
    const settledHtml = renderToStaticMarkup(<TaskFlow item={item} events={events} workers={[]} connected />)
    expect(settledHtml).not.toContain('data-node-tone="active"')
    expect(settledHtml).toContain('data-node-tone="danger"')
    expect(settledHtml).toContain('data-node-tone="ok"')
  })
})

describe('board chrome and docked flow drawer', () => {
  it('removes column top accent bars and keeps the flow drawer docked without hiding lanes', () => {
    const boardCss = readFileSync(new URL('../src/features/mission/boardSurface.css', import.meta.url), 'utf8')
    const drawerSrc = readFileSync(new URL('../src/features/mission/TaskDrawerFrame.tsx', import.meta.url), 'utf8')
    const hostSrc = readFileSync(new URL('../src/features/mission/OrcaChatHost.tsx', import.meta.url), 'utf8')
    const scrollSrc = readFileSync(new URL('../src/features/mission/columnScrollTarget.ts', import.meta.url), 'utf8')
    expect(boardCss).not.toContain('.board .col::before')
    expect(boardCss).not.toContain('border-top: 2px')
    expect(hostSrc).toContain("side !== 'terminal' && side !== 'diff' && layout === 'dock'")
    expect(drawerSrc).toContain("(base + next.extra) + 'px'")
    expect(drawerSrc).not.toContain('content.filter(')
    expect(scrollSrc).toContain('[data-task-drawer-frame]')
  })
})

describe('event rows and compact flow timeline', () => {
  it('maps probe events, collapses redundant gate receipts, and renders right-aligned metadata', () => {
    expect(eventLabel('probe_blocked')).toBe('探针拦截')
    expect(eventLabel('watchdog_alert')).toBe('异常提醒')
    expect(eventLabel('watchdog_blocked')).toBe('探针拦截')
    const at = '2026-12-20T21:51:41+08:00'
    const gateHtml = renderToStaticMarkup(<OrcaMessageRow message={{
      id: 'g1', role: 'assistant', text: '门禁已处理: answer', timestamp: Date.parse(at), turnId: 't1', tools: [],
      event: { id: 'g1', kind: 'gate_answer', actor: 'user', summary: '门禁已处理: answer', occurred_at: at },
    }} />)
    expect(gateHtml).toContain('pivot-step__head')
    expect(gateHtml).toContain('已回答')
    expect(gateHtml).not.toContain('门禁已处理')
    const probeHtml = renderToStaticMarkup(<OrcaMessageRow message={{
      id: 'p1', role: 'assistant', text: '范围偏移', timestamp: Date.parse(at), turnId: 't1', tools: [],
      event: { id: 'p1', kind: 'probe_blocked', actor: 'coordinator', summary: '范围偏移', occurred_at: at },
    }} />)
    expect(probeHtml).toContain('探针拦截')
    expect(probeHtml).not.toContain('>事件<')
    const item: WorkItemDto = {
      id: 'tf', session_id: 's', plugin: 'sample', priority: 2, goal: '紧凑流程', access: 'readonly',
      state: 'working', iteration: 1, repo: null, parent_task_id: null, after_task_id: null,
      blocker: null, next_action: null, latest_result: null, artifacts: [], created_at: at, updated_at: at,
      active_job: null,
    }
    const flowHtml = renderToStaticMarkup(<TaskFlow item={item} workers={[]} connected events={[
      { id: 'r1', kind: 'progress', actor: 'w', job_id: 'j', summary: '查找 **/qqvipbiz* 下文件', occurred_at: at },
      { id: 'g1', kind: 'gate_answer', actor: 'user', summary: '门禁已处理: answer', occurred_at: at },
    ]} />)
    expect(flowHtml).toContain('data-routine="true"')
    expect(flowHtml).toContain('<strong>查找 **/qqvipbiz* 下文件</strong>')
    expect(flowHtml).not.toContain('class="trace-summary"')
    expect(flowHtml).not.toContain('门禁已处理')
  })

  it('adds quiet copy affordances and streaming state to assistant Markdown', () => {
    const message = { id: 'a1', role: 'assistant' as const, text: '回答\n\n```ts\nconst answer = 1\n```', timestamp: 1, turnId: 't1', tools: [] }
    const complete = renderToStaticMarkup(<OrcaMessageRow message={message} />)
    expect(complete).toContain('data-chat-message="assistant"')
    expect(complete).not.toContain('data-streaming="true"')
    expect(complete).toContain('aria-label="复制回答"')
    expect(complete).toContain('md-code__lang')
    expect(complete).toContain('>ts<')
    expect(complete).toContain('aria-label="复制代码"')
    const streaming = renderToStaticMarkup(<OrcaMessageRow message={message} streaming />)
    expect(streaming).toContain('data-streaming="true"')
    expect(streaming).toContain('orca-message__cursor')
    expect(streaming).not.toContain('aria-label="复制回答"')
  })
})
