import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { readFileSync } from 'node:fs'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { GateDto, MessageDto, WorkItemDto } from '../src/contracts/api'
import { InlineDispatchCard } from '../src/features/mission/InlineDispatchCard'
import { MarkdownCodeBlock } from '../src/features/mission/MarkdownCodeBlock'
import { OnlineAgentsPopover } from '../src/features/mission/OnlineAgentsPopover'
import { GlobalStageResizeHandles } from '../src/features/mission/GlobalStageResizeHandles'
import { createDemoSeed } from '../src/dev/demoData'
import { groupDailyTurns } from '../src/plugins/daily/DailyTurnView'
import { DailyTurnNav } from '../src/plugins/daily/DailyTurnNav'
import { document, fire, fireDocument, mount } from './interactionHarness'

const now = '2026-12-30T00:00:00.000Z'
const task: WorkItemDto = {
  id: 'PIV-128', session_id: 'user:primary', state: 'waiting', plugin: 'code-worker', access: 'worktree', repo: 'pivot', priority: 0,
  goal: '等待审批的舞台任务', latest_result: null, progress_summary: '等待审批', blocker: null, next_action: null, artifacts: [], iteration: 1,
  parent_task_id: null, after_task_id: null, created_at: now, updated_at: now,
}
const gate: GateDto = { id: 'gate-1', session_id: 'user:primary', task_id: task.id, kind: 'approval', payload: { summary: '确认继续执行' }, state: 'open', expires_at: null, resolved_by: null, created_at: now }

afterEach(() => { vi.restoreAllMocks() })

describe('Wave 4 review fixes', () => {
  it('keeps DispatchTaskCard hook order stable when a call gains its task', async () => {
    const view = await mount(createElement(InlineDispatchCard, { calls: [{ id: 'call-1', input: '关联任务', presentation: { phase: 'sync', label: '等待同步', tone: 'plain' } } as never] }), { settle: false })
    try {
      await view.rerender(createElement(InlineDispatchCard, { task, gates: [gate], onAction: vi.fn(async () => undefined) }))
      expect(view.host.querySelector('[data-dispatch-task="PIV-128"]')).toBeTruthy()
    } finally { view.unmount() }
  })

  it('opens a multi-task roster by default with a concise status summary', () => {
    const working = { ...task, id: 'PIV-130', state: 'working' as const, goal: '实时执行的进度任务' }
    const html = renderToStaticMarkup(<InlineDispatchCard tasks={[task, working]} gates={[gate]} />)
    expect(html).toContain('aria-expanded="true"')
    expect(html).toContain('2 项任务')
    expect(html).toContain('1 执行中')
    expect(html).toContain('1 待审批')
    expect(html).toContain('等待审批的舞台任务')
    expect(html).toContain('实时执行的进度任务')
    expect(html).not.toContain('待处理)')
  })

  it('closes the online-agent popover immediately on an outside press', async () => {
    const view = await mount(<OnlineAgentsPopover readyAgentCount={1} mainModel="workbuddy/hy4std" workers={[]} />)
    try {
      const trigger = view.host.querySelector('button')!
      await fire(trigger, 'click')
      expect(trigger.getAttribute('aria-expanded')).toBe(true)
      await fireDocument('pointerdown', document.createElement('div'))
      expect(trigger.getAttribute('aria-expanded')).toBe(false)
      await new Promise(resolve => setTimeout(resolve, 160))
      expect(trigger.getAttribute('aria-expanded')).toBe(false)
    } finally { view.unmount() }
  })

  it('cleans copied-state timers and exposes code disclosure state', () => {
    const html = renderToStaticMarkup(<MarkdownCodeBlock code={Array.from({ length: 24 }, (_, i) => `line-${i}`).join('\n')} language="ts" />)
    expect(html).toContain('aria-expanded="false"')
    const source = readFileSync(new URL('../src/features/mission/MarkdownCodeBlock.tsx', import.meta.url), 'utf8')
    const css = readFileSync(new URL('../src/features/mission/markdownCodeBlock.css', import.meta.url), 'utf8')
    expect(source).toContain('window.clearTimeout(timer.current)')
    expect(source).toContain('mounted.current')
    expect(css).toContain("max-height: 260px")
  })

  it('anchors the global jump capsule to the measured composer height', () => {
    const source = readFileSync(new URL('../src/features/mission/OrcaChatTranscript.tsx', import.meta.url), 'utf8')
    const css = readFileSync(new URL('../src/features/mission/orcaTranscript.css', import.meta.url), 'utf8')
    expect(source).toContain('field.getBoundingClientRect().height + 10')
    expect(css).toContain('var(--native-chat-global-jump-bottom, 122px)')
  })

  it('keeps Daily demo data genuinely multi-turn and renders its page rail', () => {
    const seed = createDemoSeed()
    const turns = groupDailyTurns(seed.dailyMessages as unknown as readonly MessageDto[])
    expect(turns.length).toBeGreaterThanOrEqual(3)
    const html = renderToStaticMarkup(<DailyTurnNav turns={turns} scrollRef={{ current: null }} columnRef={{ current: null }} />)
    expect(html).toContain('data-daily-turn-nav')
  })

  it('keeps resize handles accessible and matchMedia cleanup compatible', () => {
    const html = renderToStaticMarkup(<GlobalStageResizeHandles viewportWidth={1440} sidebarWidth={240} />)
    const source = readFileSync(new URL('../src/features/mission/GlobalStageResizeHandles.tsx', import.meta.url), 'utf8')
    expect(html).toBe('')
    expect(source).toContain('removeListener?.(update)')
    expect(source).toContain('aria-valuemin={minimum}')
    expect(source).toContain('aria-valuemax={maximum}')
    expect(source).toContain('aria-valuenow={value}')
    expect(source).toContain('window.removeEventListener(\'pointermove\'')
  })
})
