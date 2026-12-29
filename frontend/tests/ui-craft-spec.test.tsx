import fs from 'node:fs'
import path from 'node:path'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { PluginState } from '../src/plugins/shared/PluginPage'
import { computeFloatingPosition, shouldFlipCursorBubble } from '../src/ui/floatingCollision'
import { HOVER_TIMING, resetHoverGroupsForTest } from '../src/ui/hoverIntent'
import { middleTruncate } from '../src/ui/overflowCraft'
import { AgentCurveLoader, buildCurveSamples } from '../src/ui/AgentCurveLoader'
import { clampThumbSize } from '../src/ui/OverlayScrollbar'
import { groupModelsByProvider } from '../src/features/settings/modelOptionGroups'
import { GroupedModelSelect } from '../src/features/settings/GroupedModelSelect'

afterEach(() => {
  resetHoverGroupsForTest()
  vi.useRealTimers()
})

describe('ui-craft-spec primitives', () => {
  it('Ep 022: renders wireframe, icon, mini, and text empty state presentations', () => {
    const wireframe = renderToStaticMarkup(
      <PluginState variant="empty" presentation="wireframe" title="还没有任务" description="派发第一条任务后显示。" />,
    )
    expect(wireframe).toContain('data-state-presentation="wireframe"')
    expect(wireframe).toContain('p2p-state__wireframe')

    const mini = renderToStaticMarkup(
      <PluginState variant="empty" presentation="mini" title="暂无记录" onRetry={() => undefined} retryLabel="刷新" />,
    )
    expect(mini).toContain('data-state-presentation="mini"')
    expect(mini).toContain('p2p-btn--ghost')

    const text = renderToStaticMarkup(
      <PluginState variant="empty" presentation="text" title="未找到匹配的对话" />,
    )
    expect(text).toContain('data-state-presentation="text"')
    expect(text).toContain('p2p-state-text')
  })

  it('Ep 025: exports intent-based hover delay constants in spec range', () => {
    expect(HOVER_TIMING.initialDelayMs).toBeGreaterThanOrEqual(300)
    expect(HOVER_TIMING.initialDelayMs).toBeLessThanOrEqual(500)
    expect(HOVER_TIMING.warmSwitchMs).toBe(0)
    expect(HOVER_TIMING.closeBufferMs).toBeGreaterThanOrEqual(150)
    expect(HOVER_TIMING.closeBufferMs).toBeLessThanOrEqual(300)
    expect(HOVER_TIMING.previewDelayMs).toBeGreaterThanOrEqual(500)
    expect(HOVER_TIMING.cascadeDelayMs).toBeGreaterThanOrEqual(150)
    expect(HOVER_TIMING.cascadeDelayMs).toBeLessThanOrEqual(250)
  })

  it('Ep 026: flips, shifts, and constrains floating layer with 16px inset and 8px gap', () => {
    const bottomClipped = computeFloatingPosition({
      trigger: { left: 1200, top: 820, right: 1320, bottom: 856, width: 120, height: 36 },
      floating: { width: 260, height: 220 },
      viewport: { width: 1440, height: 900 },
      placement: 'bottom-start',
    })
    expect(bottomClipped.flipped).toBe(true)
    expect(bottomClipped.placement).toBe('top-start')
    expect(bottomClipped.left).toBeLessThanOrEqual(1440 - 16 - 260)
    expect(bottomClipped.top).toBeGreaterThanOrEqual(16)

    const sideFlip = computeFloatingPosition({
      trigger: { left: 1300, top: 200, right: 1380, bottom: 236, width: 80, height: 36 },
      floating: { width: 220, height: 180 },
      viewport: { width: 1440, height: 900 },
      placement: 'right-start',
    })
    expect(sideFlip.flipped).toBe(true)
    expect(sideFlip.placement).toBe('left-start')

    expect(shouldFlipCursorBubble(1250, 200, 1440, false)).toBe(true)
    expect(shouldFlipCursorBubble(1205, 200, 1440, true)).toBe(true)
    expect(shouldFlipCursorBubble(1180, 200, 1440, true)).toBe(false)
  })

  it('Ep 029: middle-truncates similar filenames while preserving extension and suffix', () => {
    const a = middleTruncate('pivot-frontend-release-2026-v12.tar.gz', 28)
    const b = middleTruncate('pivot-frontend-release-2026-v13.tar.gz', 28)
    expect(a).toContain('…')
    expect(a.endsWith('.gz')).toBe(true)
    expect(b.endsWith('.gz')).toBe(true)
    expect(a).not.toBe(b)
    expect(middleTruncate('short.md', 28)).toBe('short.md')
  })

  it('Ep 031: builds 240 arc-length-uniform samples and renders all 5 loader states', () => {
    const thinking = buildCurveSamples('thinking')
    const working = buildCurveSamples('working')
    const waiting = buildCurveSamples('waiting')
    expect(thinking.length).toBe(480)
    expect(working.length).toBe(480)
    expect(waiting.length).toBe(480)
    for (const state of ['thinking', 'working', 'waiting', 'done', 'error'] as const) {
      const html = renderToStaticMarkup(<AgentCurveLoader state={state} size={18} />)
      expect(html).toContain(`data-state="${state}"`)
      expect(html).toContain('viewBox="0 0 64 64"')
    }
  })

  it('Ep 032: clamps overlay scrollbar thumb between 32px and 40% of track', () => {
    expect(clampThumbSize(500, 490, 500)).toBe(200)
    expect(clampThumbSize(500, 20, 5000)).toBe(32)
    expect(clampThumbSize(500, 500, 500)).toBe(0)
  })

  it('groups models by true operator with Flash-first for super-agent and smart-first for worker', () => {
    const sample = [
      'workbuddy/echo-ctrl-aicc',
      'workbuddy/hy4std',
      'workbuddy/hy4.1-flash',
      'workbuddy/claude-opus-5.5',
      'workbuddy/claude-haiku-5.5',
      'workbuddy/deepseek-v4.1-flash-1017-aicc',
      'workbuddy/glm-5.4',
      'workbuddy/gpt-6.3-astra',
      'workbuddy/gemini-2.5-flash',
    ]
    const superGrouped = groupModelsByProvider(sample, 'super-agent')
    expect(superGrouped.recommended.length).toBeGreaterThanOrEqual(3)
    expect(superGrouped.recommended.every(m => m.flash)).toBe(true)
    expect(superGrouped.recommended[0]!.shortId).toBe('hy4.1-flash')
    const anthropicSuper = superGrouped.groups.find(g => g.id === 'anthropic')!
    expect(anthropicSuper.items[0]!.shortId).toBe('claude-haiku-5.5')
    const hunyuanSuper = superGrouped.groups.find(g => g.id === 'hunyuan')!
    expect(hunyuanSuper.items[0]!.shortId).toBe('hy4.1-flash')
    expect(superGrouped.groups.flatMap(g => g.items).at(-1)?.debug || superGrouped.groups.some(g => g.items.at(-1)?.debug)).toBe(true)

    const workerGrouped = groupModelsByProvider(sample, 'worker')
    expect(workerGrouped.recommended.every(m => !m.flash && !m.debug)).toBe(true)
    expect(workerGrouped.recommended[0]!.shortId).toBe('claude-opus-5.5')
    const anthropicWorker = workerGrouped.groups.find(g => g.id === 'anthropic')!
    expect(anthropicWorker.items[0]!.shortId).toBe('claude-opus-5.5')

    const triggerHtml = renderToStaticMarkup(
      <GroupedModelSelect
        role="super-agent"
        ariaLabel="选择主脑模型"
        value="workbuddy/hy4.1-flash"
        models={sample}
        onChange={() => undefined}
      />,
    )
    expect(triggerHtml).toContain('hy4.1-flash')
    expect(triggerHtml).toContain('Flash')
    expect(triggerHtml).toContain('aria-expanded="false"')
  })

  it('red lines: new craft CSS/TSX files have zero backdrop-filter, zero Sparkles, and y in [0,1]', () => {
    const uiDir = path.resolve(process.cwd(), 'src/ui')
    const files = [
      'hoverIntent.ts',
      'floatingCollision.ts',
      'overflowCraft.tsx',
      'overflowCraft.css',
      'useSmoothStream.ts',
      'AgentCurveLoader.tsx',
      'agentCurveLoader.css',
      'OverlayScrollbar.tsx',
      'overlayScrollbar.css',
      'StickyTableScroll.tsx',
      'useMobileTabCollapse.ts',
    ]
    for (const file of files) {
      const content = fs.readFileSync(path.join(uiDir, file), 'utf8')
      expect(content).not.toMatch(/backdrop-filter/i)
      expect(content).not.toMatch(/Sparkles|✦/)
      expect(content).not.toMatch(/#[0-9a-fA-F]{3,8}\b/)
      for (const match of content.matchAll(/cubic-bezier\(\s*[^,]+,\s*([^,]+),\s*[^,]+,\s*([^)]+)\)/g)) {
        const y1 = Number(match[1])
        const y2 = Number(match[2])
        expect(y1).toBeGreaterThanOrEqual(0)
        expect(y1).toBeLessThanOrEqual(1)
        expect(y2).toBeGreaterThanOrEqual(0)
        expect(y2).toBeLessThanOrEqual(1)
      }
    }
  })
})
