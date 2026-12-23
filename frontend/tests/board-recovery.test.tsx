import { act, createRef } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { WorkItemDto } from '../src/contracts/api'
import { BoardTransitions } from '../src/features/mission/BoardTransitions'
import MissionControlStage from '../src/features/mission/MissionControlStage'
import { useReduceMotion } from '../src/features/mission/boardMotion'
import SchemaSettingsPane from '../src/features/settings/SchemaSettingsPane'
import { setDisplayOption } from '../src/lib/appearance'
import { INITIAL_STATE, reduceConsoleState, type ConsoleState } from '../src/lib/store'

const task: WorkItemDto = {
  id: 'task-1', session_id: 's', state: 'working', plugin: 'x', access: 'readonly', repo: null, priority: 2,
  goal: '核对交付', latest_result: null, blocker: null, next_action: null, artifacts: [], iteration: 1,
  parent_task_id: null, after_task_id: null, created_at: '', updated_at: '',
}
const ready = reduceConsoleState(INITIAL_STATE, { type: 'snapshot', snapshot: { ...INITIAL_STATE, sessionId: 's' } })
function board(view: ConsoleState, searchQuery = '') {
  return renderToStaticMarkup(<MissionControlStage view={view} dispatch={{ setTaskPriority: vi.fn() } as never}
    theme="light" mission={{ searchQuery } as never} />)
}

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('board snapshots and local drafts', () => {
  it('waits for the session before counting notes and never reports a failed load as empty', () => {
    const failed = reduceConsoleState(INITIAL_STATE, { type: 'disconnect' })
    for (const view of [INITIAL_STATE, failed]) {
      const html = board(view)
      expect(html).not.toMatch(/data-mission-empty=|暂无待办|data-mission-column-count="todo"/)
      expect(html).toContain('确认会话后可查看和新建本机待办')
    }
    expect(board(failed)).toContain('未能读取任务')
    expect(board(failed)).toContain('重新连接')
    const signedOut = reduceConsoleState(INITIAL_STATE, { type: 'disconnect', error: '当前浏览器尚未登录本机工作台，请运行 ./pivot login 完成登录。' })
    expect(board(signedOut)).toContain('<strong>未登录</strong> — 当前浏览器尚未登录本机工作台')
    expect(board(signedOut)).not.toContain('控制面未连接')
    expect(board(ready)).toContain('data-mission-empty="all"')
    expect(board(ready)).toContain('打开对话')
    expect(board({ ...ready, items: [task] }, '不存在')).toContain('查看全部任务')
    expect(board({ ...ready, items: [task] })).not.toContain('data-mission-empty=')
  })

  it('keeps the last record static and read-only during resync and disconnect, then resumes on snapshot', () => {
    const running = { ...ready, items: [task] }
    const resync = reduceConsoleState(running, { type: 'activity-resync' })
    const dropped = reduceConsoleState(resync, { type: 'disconnect' })
    expect(board(resync)).toContain('data-mission-resync')
    expect(board(dropped)).toContain('data-mission-offline')
    for (const view of [resync, dropped]) {
      const html = board(view)
      expect(html).toContain('上次同步：执行中')
      expect(html).toContain('data-status="stale"')
      expect(html).not.toMatch(/data-status="running"|data-mission-empty-column="attention"/)
      expect(html).toMatch(/<select[^>]*aria-label="调整优先级：核对交付"[^>]*disabled/)
    }
    const restored = reduceConsoleState(dropped, { type: 'snapshot', snapshot: running })
    expect(board(restored)).toContain('data-status="running"')
    expect(board(restored)).not.toMatch(/data-mission-offline|data-mission-resync|data-status="stale"/)
  })

  it('exposes only the monochrome light/dark/system mode control without extra themes', () => {
    const html = renderToStaticMarkup(<SchemaSettingsPane view={ready} dispatch={{} as never} theme="light" />)
    expect(html).toContain('黑白中性配色')
    expect(html).toContain('跟随系统')
    expect(html).not.toMatch(/data-theme-swatch|界面材质|霜玻璃|白纸|纯白|type="file"|主题商店|aria-label="导入主题"/)
  })
})

describe('board animation policy', () => {
  it('avoids layout work for repeated SSE, batches, reduced motion and snapshot recovery', async () => {
    const { mount } = await import('./interactionHarness')
    vi.stubGlobal('CSS', { escape: (id: string) => id })
    const ref = createRef<HTMLDivElement>()
    const render = (a: string, b: string, reduce = false, connected = true, scope = 's1') =>
      <BoardTransitions board={ref} scope={scope} lanes={new Map([['a', a], ['b', b]])}
        reduce={reduce} connected={connected} dragging={false}>
        <div ref={ref}><article data-mission-card-id="a" /><article data-mission-card-id="b" /></div>
      </BoardTransitions>
    const { host, unmount, rerender } = await mount(render('running', 'running'), { settle: false })
    try {
      const cards = host.querySelectorAll('article')
      const reads = cards.map(card => vi.spyOn(card, 'getBoundingClientRect'))
      await rerender(render('running', 'running'))
      expect(host.querySelector('.board-live')?.textContent).toBe('')
      await rerender(render('completed', 'attention'))
      expect(host.querySelector('.board-live')?.textContent).toBe('2 项任务状态已更新')
      await rerender(render('completed', 'other'))
      await rerender(render('running', 'other', true))
      await rerender(render('completed', 'other', false, false))
      await rerender(render('running', 'other', false, true, 's2'))
      for (const read of reads) expect(read).not.toHaveBeenCalled()
      await rerender(render('completed', 'other', false, true, 's2'))
      expect(reads[0]).toHaveBeenCalledOnce()
    } finally { unmount() }
  })

  it('keeps one visual copy for a single move, then cleans up on overlap, reduction or disconnect', async () => {
    const { mount, document } = await import('./interactionHarness')
    vi.stubGlobal('CSS', { escape: (id: string) => id })
    const ref = createRef<HTMLDivElement>()
    const render = (lane: string, reduce = false, connected = true) =>
      <BoardTransitions board={ref} scope="s" lanes={new Map([['a', lane]])}
        reduce={reduce} connected={connected} dragging={false}>
        <div ref={ref}><article data-mission-card-id="a" /></div>
      </BoardTransitions>
    const { host, unmount, rerender } = await mount(render('running'), { settle: false })
    try {
      const board = host.querySelector('div')!
      const card = host.querySelector('article')!
      const rect = { ...board.getBoundingClientRect(), width: 100, height: 100, right: 100, bottom: 100 }
      const animate = vi.fn(() => ({ cancel: vi.fn() }))
      const copy = Object.assign(document.createElement('article'), { dataset: {}, animate, remove: vi.fn() })
      Object.assign(board, { getBoundingClientRect: () => rect, append: vi.fn() })
      Object.assign(card, { getBoundingClientRect: () => rect, animate, cloneNode: () => copy })
      await rerender(render('attention'))
      expect(card.style.opacity).toBe('0')
      expect(copy.getAttribute('aria-hidden')).toBe('true')
      await rerender(render('attention'))
      expect(animate).toHaveBeenCalledOnce()
      await rerender(render('running'))
      expect(card.style.opacity).toBeUndefined()
      expect(animate).toHaveBeenCalledOnce()
      await rerender(render('attention'))
      await rerender(render('attention', true))
      expect(card.style.opacity).toBeUndefined()
      await rerender(render('running'))
      await rerender(render('running', false, false))
      expect(card.style.opacity).toBeUndefined()
      expect(copy.remove).toHaveBeenCalledTimes(3)
      expect(board.listeners.get('scroll')).toHaveLength(0)
      expect(card.listeners.get('focusin')).toHaveLength(0)
    } finally { unmount() }
  })

  it('observes live OS changes, honors local reduction and removes the listener on unmount', async () => {
    const { mount, document } = await import('./interactionHarness')
    Object.assign(document.documentElement, { dataset: {} })
    const listeners = new Set<() => void>()
    const media = {
      matches: false,
      addEventListener: (_: string, fn: () => void) => listeners.add(fn),
      removeEventListener: (_: string, fn: () => void) => listeners.delete(fn),
    }
    vi.spyOn(window, 'matchMedia').mockReturnValue(media as unknown as MediaQueryList)
    function Probe() { return <span>{String(useReduceMotion())}</span> }
    const { host, unmount } = await mount(<Probe />)
    try {
      expect(host.textContent).toBe('false')
      await act(() => { media.matches = true; listeners.forEach(notify => notify()) })
      expect(host.textContent).toBe('true')
      await act(() => { setDisplayOption('reduceMotion', true) })
      await act(() => { media.matches = false; listeners.forEach(notify => notify()) })
      expect(host.textContent).toBe('true')
      await act(() => { setDisplayOption('reduceMotion', false) })
      expect(host.textContent).toBe('false')
    } finally {
      unmount()
      setDisplayOption('reduceMotion', false)
    }
    expect(listeners.size).toBe(0)
  })
})
