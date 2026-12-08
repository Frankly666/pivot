/** M1–M5 in-task dialogue motion: thresholds, presence rhythm, one-slot states, strip, skeleton.
 * Static-file assertions cover CSS/Motion rhythm; the React 19 client harness covers live state.
 */
import { describe, expect, it, vi } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import { act } from 'react'
import { el, fire, mount, type } from './interactionHarness'
import type { TaskEventDto, WorkItemDto } from '../src/contracts/api'
import { KernelTransport } from '../src/lib/transport'
import { MissionComposer } from '../src/features/mission/MissionComposer'
import { MissionTaskModal } from '../src/features/mission/MissionTaskModal'
import { TaskTimeline, toolLine } from '../src/features/mission/TaskTimeline'
import { BackToBottomButton, RunningStrip, SendSlotIcon, TimelineSkeleton, sendSlotState } from '../src/features/mission/DialogueMotionParts'
import { MOTION_DUR, MOTION_EASE, dialogueMotion, dialogueTransition } from '../src/features/mission/boardMotion'
import { AT_BOTTOM_THRESHOLD_PX, FOLLOW_BOTTOM_THRESHOLD_PX, PROGRAMMATIC_SCROLL_GUARD_MS, bottomState, distanceFromBottom } from '../src/features/mission/useStickToBottom'

const css = readFileSync(new URL('../src/styles/dialogue-motion.css', import.meta.url), 'utf8')
const boardCss = readFileSync(new URL('../src/styles/board-motion.css', import.meta.url), 'utf8')
const main = readFileSync(new URL('../src/main.tsx', import.meta.url), 'utf8')
const composerSource = readFileSync(new URL('../src/features/mission/MissionComposer.tsx', import.meta.url), 'utf8')
const timelineSource = readFileSync(new URL('../src/features/mission/TaskTimeline.tsx', import.meta.url), 'utf8')
const modalSource = readFileSync(new URL('../src/features/mission/MissionTaskModal.tsx', import.meta.url), 'utf8')

const item = (): WorkItemDto => ({
  id: 'tsk_1', session_id: 'user:primary', state: 'done', plugin: 'x', access: 'readonly', repo: null, priority: 2,
  goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
  parent_task_id: null, after_task_id: null, created_at: '', updated_at: '',
})
const event = (overrides: Partial<TaskEventDto> = {}): TaskEventDto => ({
  id: 'evt_tool', kind: 'job_leased', summary: '工作机领取了任务租约', actor: 'wrk_1', occurred_at: '2026-12-08T00:00:00Z', ...overrides,
})
const noopComposer = {
  connected: true, activeTurnId: null, seedText: '', tasks: [], preferences: {},
  transport: { attachmentPreview: () => '' },
  onUpload: async () => ({ handle: 'h', title: 't', media_type: 'text/plain' as const, size: 1 }),
  onSend: async () => ({ message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: 't', status: 'pending' as const, duplicate: false }),
  onConfigureModel: () => undefined,
}

describe('M1 · stick-to-bottom thresholds and back-to-bottom button', () => {
  it('uses two thresholds (4px follow, 100px button) and a 150ms programmatic guard', () => {
    expect(FOLLOW_BOTTOM_THRESHOLD_PX).toBe(4)
    expect(AT_BOTTOM_THRESHOLD_PX).toBe(100)
    expect(PROGRAMMATIC_SCROLL_GUARD_MS).toBe(150)
    expect(distanceFromBottom(500, 400, 1000)).toBe(100)
    expect(distanceFromBottom(950, 100, 1000)).toBe(0)
    expect(bottomState(0)).toEqual({ following: true, showButton: false })
    expect(bottomState(4)).toEqual({ following: true, showButton: false })
    expect(bottomState(5)).toEqual({ following: false, showButton: false })
    expect(bottomState(100)).toEqual({ following: false, showButton: false })
    expect(bottomState(101)).toEqual({ following: false, showButton: true })
  })
  it('merges scrolls in one rAF, guards programmatic scrolls, and observes content growth', () => {
    const hook = readFileSync(new URL('../src/features/mission/useStickToBottom.ts', import.meta.url), 'utf8')
    expect(hook).toContain('requestAnimationFrame')
    expect(hook).toContain('ResizeObserver')
    expect(hook).toContain('behavior: \'smooth\'')
    expect(hook).toMatch(/guardUntil\.current = Date\.now\(\) \+ PROGRAMMATIC_SCROLL_GUARD_MS/)
    expect(hook).toContain('scroll.addEventListener(\'scroll\', scheduleAutoFollow')
  })
  it('renders a 40px round button with AnimatePresence opacity + y(4→0) at slow 240ms, no hover scale-110', () => {
    const html = renderToStaticMarkup(createElement(BackToBottomButton, { onClick: () => undefined }))
    expect(html).toContain('aria-label="回到底部"')
    expect(html).toContain('timeline-back-to-bottom')
    expect(modalSource).toContain('<AnimatePresence initial={false}>')
    expect(modalSource).toContain('dialogueMotion.bottomButton')
    expect(dialogueMotion.bottomButton).toEqual({ initial: { opacity: 0, y: 4 }, animate: { opacity: 1, y: 0 }, exit: { opacity: 0, y: 4 } })
    expect(dialogueTransition('bottomButton', false)).toEqual({ duration: MOTION_DUR.slow, ease: MOTION_EASE })
    expect(dialogueTransition('bottomButton', true)).toEqual({ duration: 0 })
    expect(css).toContain('width: 40px;\n  height: 40px;')
    expect(css).toMatch(/\.timeline-back-to-bottom \{[^}]*border-radius: 999px/)
    expect(css).not.toContain('scale(1.1')
    expect(css).not.toContain('scale-110')
  })
  it('wires the scroll container and content node in the existing modal', () => {
    expect(modalSource).toContain('className="mission-modal-body" ref={scrollRef}')
    expect(modalSource).toContain('contentRef={contentRef}')
    const html = renderToStaticMarkup(createElement(MissionTaskModal, {
      ...noopComposer, item: item(), onClose: () => undefined, onContinue: noopComposer.onSend as never, dispatchedTurnId: null, activeTurnStatus: null,
      transport: new KernelTransport('/api/v1'),
    }))
    expect(html).toContain('class="mission-modal-body"')
    expect(html).toContain('mission-modal-composer')
  })
})

describe('M2 · tool card chevron / height / one-shot auto-expand', () => {
  it('keeps the human-readable line at <=60 characters', () => {
    const short = toolLine('工作机领取了任务租约，准备执行')
    const long = toolLine('工具执行摘要 '.repeat(40))
    expect(short).toBe('工作机领取了任务租约，准备执行')
    expect([...long].length).toBeLessThanOrEqual(60)
    expect(long.endsWith('…')).toBe(true)
    expect(toolLine(' 多个\n空白  字符 ')).toBe('多个 空白 字符')
  })
  it('rotates the chevron 90° with dur-med and animates content height', () => {
    expect(css).toContain('transition: transform var(--dur-med) var(--ease-out)')
    expect(css).toContain("transform: rotate(90deg)")
    expect(timelineSource).toContain('<AnimatePresence initial={false}>')
    expect(timelineSource).toContain('dialogueMotion.strip')
    expect(dialogueTransition('content', false)).toEqual({ duration: MOTION_DUR.slow, ease: MOTION_EASE })
    expect(dialogueTransition('content', true)).toEqual({ duration: 0 })
  })
  it('auto-opens a running card once but never reopens after the user toggles', async () => {
    expect(timelineSource).toContain('userToggled.current = true')
    expect(timelineSource).toContain('autoExpanded.current')
    const { host, unmount } = await mount(el(TaskTimeline, { events: [event()] }), { settle: false })
    const card = () => host.querySelector('.tool-activity-card')!
    await act(async () => { await Promise.resolve() })
    expect(String(card().attributes.get('data-tool-card-open'))).toBe('true') // one-shot auto-expand
    // The user collapses it; the one-shot auto-expand must never fire again.
    await fire(host.querySelector('.tool-activity-card__toggle')!, 'click')
    expect(String(card().attributes.get('data-tool-card-open'))).toBe('false')
    expect(timelineSource).toContain('if (autoExpanded.current || userToggled.current) return')
    expect(String(host.querySelector('.tool-activity-card__toggle')!.attributes.get('aria-expanded'))).toBe('false')
    unmount()
  })
  it('does not regress heartbeat filtering, 8-step collapse or the worker strip', () => {
    const many = Array.from({ length: 10 }, (_, i) => event({ id: `e${i}`, kind: 'progress', summary: `步骤 ${i}` }))
    const html = renderToStaticMarkup(createElement(TaskTimeline, { events: [event(), ...many, event({ id: 'hb', kind: 'heartbeat', summary: '心跳' })] }))
    expect(html).toContain('展开全部')
    expect(html).not.toContain('心跳')
    expect(html).toContain('data-task-worker-strip')
    expect((html.match(/class="timeline__step"/g) ?? []).length).toBe(8)
  })
})

describe('M3 · one round send slot (send / sending / queued), no abort control', () => {
  it('maps states from existing product rules: running turns still queue sends', () => {
    expect(sendSlotState({ sending: false, hasDraft: false, activeTurnId: null })).toBe('send')
    expect(sendSlotState({ sending: true, hasDraft: true, activeTurnId: 'trn_1' })).toBe('sending')
    expect(sendSlotState({ sending: false, hasDraft: true, activeTurnId: 'trn_1', activeTurnStatus: 'processing' })).toBe('queued')
    expect(sendSlotState({ sending: false, hasDraft: true, activeTurnId: null, activeTurnStatus: 'pending' })).toBe('queued')
    expect(sendSlotState({ sending: false, hasDraft: false, activeTurnId: 'trn_1' })).toBe('send')
  })
  it('cross-fades the icon in one circle, fast 120ms, scale 0.9→1 without overshoot', () => {
    for (const state of ['send', 'sending', 'queued'] as const) {
      const html = renderToStaticMarkup(createElement(SendSlotIcon, { state }))
      expect(html).toContain('mission-composer__send-slot')
      expect(html).toContain(`data-send-slot="${state}"`)
      expect(html.match(/mission-composer__send-slot-icon/g)).toHaveLength(1)
    }
    expect(dialogueMotion.slotIcon).toEqual({ initial: { opacity: 0, scale: 0.9 }, animate: { opacity: 1, scale: 1 }, exit: { opacity: 0, scale: 0.9 } })
    expect(dialogueTransition('slotIcon', false)).toEqual({ duration: MOTION_DUR.fast, ease: MOTION_EASE })
    const parts = readFileSync(new URL('../src/features/mission/DialogueMotionParts.tsx', import.meta.url), 'utf8')
    expect(parts).toContain('<AnimatePresence initial={false}>')
    expect(parts).toContain('key={state}')
    expect(css).toContain('grid-area: 1 / 1')
    expect(MOTION_EASE).toEqual([0.2, 0.8, 0.2, 1])
  })
  it('shows the queued icon while a turn is active and keeps submitting allowed', async () => {
    const onSend = vi.fn(async () => ({ message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: 't', status: 'pending' as const, duplicate: false }))
    const { host, rerender } = await mount(el(MissionComposer, { ...noopComposer, onSend }), { settle: false })
    expect(host.querySelector('.mission-composer__send-slot')!.attributes.get('data-send-slot')).toBe('send')
    await type(host.querySelector('textarea')!, '排队一条')
    await rerender(el(MissionComposer, { ...noopComposer, onSend, activeTurnId: 'trn_1', activeTurnStatus: 'processing' }))
    expect(host.querySelector('.mission-composer__send-slot')!.attributes.get('data-send-slot')).toBe('queued')
    expect(host.querySelector('.mission-composer__status')!.textContent).toBe('运行中·下一条指令将排队')
    await fire(host.querySelector('textarea')!, 'keydown', { key: 'Enter' })
    expect(onSend).toHaveBeenCalledTimes(1)
  })
  it('switches the icon to sending while a submission is in flight, then back to send', async () => {
    let finish!: (receipt: unknown) => void
    const gate = new Promise((resolve) => { finish = resolve })
    const onSend = async () => gate
    const { host, unmount } = await mount(el(MissionComposer, { ...noopComposer, onSend: onSend as never }), { settle: false })
    await type(host.querySelector('textarea')!, '一条')
    const area = host.querySelector('textarea')!
    const key = Object.keys(area).find((name) => name.startsWith('__reactProps'))!
    const props = (area as never as Record<string, Record<string, unknown>>)[key]
    await act(async () => {
      (props.onKeyDown as (event: unknown) => void)({
        key: 'Enter', preventDefault: () => undefined, stopPropagation: () => undefined,
        nativeEvent: { isComposing: false, keyCode: 13 }, shiftKey: false, altKey: false,
        ctrlKey: false, metaKey: false, repeat: false,
      })
    })
    expect(host.querySelector('.mission-composer__send-slot')!.attributes.get('data-send-slot')).toBe('sending')
    // Cross-fade: the outgoing glyph is still exiting in the same circle.
    expect(host.querySelectorAll('.mission-composer__send-slot-icon').length).toBeLessThanOrEqual(2)
    await act(async () => {
      finish({ message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: 't', status: 'pending', duplicate: false })
      await gate
    })
    await act(async () => { await new Promise(r => setTimeout(r, 240)) })
    expect(host.querySelector('.mission-composer__send-slot')!.attributes.get('data-send-slot')).toBe('send')
    expect(host.querySelectorAll('.mission-composer__send-slot-icon')).toHaveLength(1)
    unmount()
  })
  it('introduces no abort control or forbidden wording anywhere in the product source', () => {
    const sources = [css, composerSource, timelineSource, modalSource, main, boardCss]
    for (const word of ['T3', 'Orca', 'Stop', '停止', '中断']) {
      for (const source of sources) expect(source).not.toContain(word)
    }
    for (const source of sources) expect(source).not.toContain('spring')
  })
})

describe('M4 · running strip above the composer, opacity-only breath', () => {
  it('renders "正在做" outside the message flow and disappears with the turn', () => {
    const html = renderToStaticMarkup(createElement(RunningStrip, { activity: { summary: '工作机领取了任务租约', actor: 'wrk_1' }, reduce: false, running: true }))
    expect(html).toContain('data-task-running-strip="true"')
    expect(html).toContain('正在做')
    expect(html).toContain('工作机领取了任务租约')
    expect(html).toContain('wrk_1')
    expect(html).not.toContain('timeline__step')
    expect(renderToStaticMarkup(createElement(RunningStrip, { activity: null, reduce: false, running: false }))).not.toContain('data-task-running-strip')
    expect(modalSource.indexOf('<RunningStrip')).toBeLessThan(modalSource.indexOf('className="mission-modal-composer"'))
    expect(modalSource.indexOf('mission-modal-body" ref={scrollRef}')).toBeLessThan(modalSource.indexOf('<RunningStrip'))
    expect(modalSource.indexOf('<RunningStrip')).toBeLessThan(modalSource.indexOf('className="mission-modal-composer"'))
  })
  it('breathes only opacity at ~1.6s and is disabled under reduced motion', () => {
    expect(css).toContain('animation: dialogue-live-breathe 1.6s ease-in-out infinite alternate')
    expect(css).toContain('@keyframes dialogue-live-breathe { from { opacity: 0.4; } to { opacity: 1; } }')
    expect(css).not.toMatch(/dialogue-live-breathe[^}]*transform/)
    expect(css).toContain('@media (prefers-reduced-motion: reduce)')
    expect(css).toContain('.mission-running-strip__live i, .worker-strip__live i, .tool-activity-card__live i { animation: none; opacity: 1; }')
    expect(dialogueTransition('strip', false)).toEqual({ duration: MOTION_DUR.med, ease: MOTION_EASE })
    expect(dialogueTransition('strip', true)).toEqual({ duration: 0 })
  })
})

describe('M5 · first-load event skeleton with shimmer', () => {
  it('alternates left/right bubbles and uses Pivot tokens, static under reduced motion', () => {
    const html = renderToStaticMarkup(createElement(TimelineSkeleton))
    expect(html).toContain('data-task-timeline="loading"')
    expect((html.match(/timeline-skeleton__row is-left/g) ?? []).length).toBe(2)
    expect((html.match(/timeline-skeleton__row is-right/g) ?? []).length).toBe(2)
    expect(css).toContain('animation: dialogue-skeleton-shimmer 1.6s linear infinite')
    expect(css).toContain('background-size: 200% 100%')
    expect(css).toContain('var(--canvas)')
    expect(css).toContain('var(--hairline)')
    expect(css).toContain('var(--surface-inset)')
    expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\) \{[^}]*animation: none; background: var\(--surface-inset\)/)
    expect(modalSource).toContain('status === \'loading\' ? <TimelineSkeleton')
    expect(modalSource).not.toContain('正在读取执行步骤…</p>')
  })
  it('is additive: imported after board-motion.css and keeps the board rhythm untouched', () => {
    expect(main.indexOf('dialogue-motion.css')).toBeGreaterThan(main.indexOf('board-motion.css'))
    expect(main.indexOf('board-motion.css')).toBeGreaterThan(main.indexOf('mission.css'))
    expect(css).not.toContain('grid-template-columns')
    expect(css).not.toContain('656')
    expect(css).not.toContain('--dur-fast:')
    expect(css).toContain('var(--dur-med) var(--ease-out)')
  })
})
