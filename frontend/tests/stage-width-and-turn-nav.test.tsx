import { renderToStaticMarkup } from 'react-dom/server'
import { readFileSync } from 'node:fs'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { OnlineAgentsPopover } from '../src/features/mission/OnlineAgentsPopover'
import { buildChatTurnNavEntries, ChatTurnNav } from '../src/ui/ChatTurnNav'
import { clampStageWidthPx, readStageWidthPref, resolveStageWidthPx, toggleStageWidthMode, writeStageWidthPref } from '../src/lib/stageWidthPrefs'

const source = Array.from({ length: 16 }, (_, index) => ({ id: `turn-${index}`, question: `问题 ${index}`, preview: `回答 ${index}`, timeLabel: '12:00' }))

describe('Wave 2 flagship conversation geometry', () => {
  afterEach(() => { vi.unstubAllGlobals() })
  it('resolves standard, wide and clamped custom widths', () => {
    expect(resolveStageWidthPx({ mode: 'standard' }, 1440, 240)).toBe(860)
    expect(resolveStageWidthPx({ mode: 'wide' }, 1440, 240)).toBe(1140)
    expect(resolveStageWidthPx({ mode: 'custom', customWidth: 420 }, 1440, 240)).toBe(560)
    expect(resolveStageWidthPx({ mode: 'custom', customWidth: 2000 }, 1440, 240)).toBe(1172)
    expect(clampStageWidthPx(700, 1024, 240)).toBe(700)
    expect(toggleStageWidthMode({ mode: 'standard' })).toEqual({ mode: 'wide' })
    expect(toggleStageWidthMode({ mode: 'wide' })).toEqual({ mode: 'standard' })
  })
  it('round-trips safe storage and falls back from damaged JSON', () => {
    const values = new Map<string, string>()
    vi.stubGlobal('localStorage', { getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => values.set(key, value) })
    writeStageWidthPref({ mode: 'custom', customWidth: 888 })
    expect(readStageWidthPref()).toEqual({ mode: 'custom', customWidth: 888 })
    values.set('pivot.globalStage.width.v1', '{bad')
    expect(readStageWidthPref()).toEqual({ mode: 'standard' })
  })
  it('builds compressed marks and the stage rail structure', () => {
    const entries = buildChatTurnNavEntries(source, 14)
    expect(entries).toHaveLength(16)
    expect(entries[0]?.compressed).toBe(true)
    expect(entries[14]?.compressed).toBe(false)
    const html = renderToStaticMarkup(<ChatTurnNav turns={source} scrollRef={{ current: null }} itemSelector={id => `[data-id="${id}"]`} variant="stage" />)
    expect(html).toContain('chat-turn-nav--stage')
    expect(html).toContain('第 16/16 轮')
  })
  it('keeps resize affordances keyboard and pointer accessible', () => {
    const source = readFileSync(new URL('../src/features/mission/GlobalStageResizeHandles.tsx', import.meta.url), 'utf8')
    expect(source).toContain('role="separator"')
    expect(source).toContain('ArrowRight')
    expect(source).toContain('onDoubleClick={reset}')
    expect(source).toContain('setPointerCapture')
  })
  it('renders the real agent popover trigger without fabricated status data', () => {
    const html = renderToStaticMarkup(<OnlineAgentsPopover readyAgentCount={0} mainModel="workbuddy/gpt-6.3-astra" workers={[]} onOpenExecutors={vi.fn()} />)
    expect(html).toContain('查看在线执行器与路由策略')
    expect(html).toContain('gpt-6.3-astra')
    expect(html).not.toContain('假数据')
  })
})
