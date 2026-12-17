/** §B HARD rework (SA-19): single CSS defs, assistant copy, artifact folds, Markdown chrome,
 * diff/work-group shells and the drag overlay. Static file assertions + React 19 client harness. */
import { describe, expect, it, vi } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import { act } from 'react'
import { el, fire, mount } from './interactionHarness'
import type { TaskEventDto } from '../src/contracts/api'
import { KernelTransport } from '../src/lib/transport'
import { MissionComposer } from '../src/features/mission/MissionComposer'
import { ArtifactCard } from '../src/features/mission/ArtifactCard'
import { CopyButton } from '../src/features/mission/CopyButton'
import { TaskTimeline } from '../src/features/mission/TaskTimeline'
import { Markdown, renderMarkdown, tableToMarkdown } from '../src/lib/markdown'
import { formatDiffCount, readDiffHint } from '../src/features/mission/timelineDiff'

const css = readFileSync(new URL('../src/styles/mission.css', import.meta.url), 'utf8')
const boardCss = readFileSync(new URL('../src/styles/board-motion.css', import.meta.url), 'utf8')
const stage = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')
const modal = readFileSync(new URL('../src/features/mission/MissionTaskModal.tsx', import.meta.url), 'utf8')
const composerSource = readFileSync(new URL('../src/features/mission/MissionComposer.tsx', import.meta.url), 'utf8')
const markdownSource = readFileSync(new URL('../src/lib/markdown.tsx', import.meta.url), 'utf8')
const timeline = readFileSync(new URL('../src/features/mission/TaskTimeline.tsx', import.meta.url), 'utf8')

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

describe('HARD 1 · single turn bubble definition', () => {
  it('owns the bubble and turn divider only in the donor section', () => {
    const bubbleRules = [...css.matchAll(/^\.turn__bubble\s*\{/gm)]
    const dividerRules = [...css.matchAll(/^\.turn \+ \.turn\s*\{/gm)]
    expect(bubbleRules).toHaveLength(1)
    expect(dividerRules).toHaveLength(1)
    expect(css).not.toContain('max-width: 78%')
    expect(css).not.toContain('border-radius: 10px 10px 5px 10px')
    expect(css).toMatch(/\.turn \+ \.turn \{ padding-top: 12px; border-top: 0; \}/)
    expect(css).toMatch(/\.turn__bubble \{[^}]*max-width: 80%/)
    expect(css).toMatch(/\.turn__bubble \{[^}]*border-radius: var\(--pivot-radius-2xl\)/)
    // The surviving rule must live after the original composer section, i.e. in the transplant.
    const transplant = css.indexOf('/* Timeline lane + row frames')
    expect(transplant).toBeGreaterThan(0)
    expect(css.indexOf('.turn__bubble {', transplant)).toBe(css.indexOf('.turn__bubble {'))
    expect(css).not.toMatch(/^\.turn \+ \.turn \{[^}]*border-top: 1px/gm)
    expect(css).toContain('@media (prefers-reduced-motion: reduce)')
  })
})

describe('HARD 2 · assistant copy meta', () => {
  it('appears after the turn ends with Chinese aria labels and a fast rhythm', () => {
    // SA-33 tighten: the global turn log (assistant copy meta) no longer lives in the left dispatch rail.
    expect(stage).not.toContain('data-left-dispatch')
    expect(stage).not.toContain('data-assistant-meta')
    expect(css).toMatch(/\.turn__meta \{[^}]*transition: opacity var\(--dur-fast\)/)
    const html = renderToStaticMarkup(createElement(CopyButton, { text: '正文' }))
    expect(html).toContain('aria-label="复制"')
    expect(html).toContain('data-copy-state="idle"')
    expect(html).not.toMatch(/Stop|T3|Orca/)
  })
  it('flips to the Check state on a successful clipboard write', async () => {
    const writeText = vi.fn(async () => undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const { host, unmount } = await mount(el(CopyButton, { text: '正文' }), { settle: false })
    const button = host.querySelector('.copy-button')!
    await fire(button, 'click')
    expect(writeText).toHaveBeenCalledWith('正文')
    expect(button.attributes.get('aria-label')).toBe('已复制')
    expect(button.attributes.get('data-copy-state')).toBe('copied')
    expect(host.querySelector('.lucide-check')).not.toBeNull()
    unmount()
    vi.unstubAllGlobals()
  })
})

describe('HARD 3 · collapsible artifact card', () => {
  const artifact = { kind: 'report', uri: '/api/v1/user/artifacts/a', sha256: 'a', title: '验收报告', size: 4096 }
  it('shows a title + count head, closed by default, and neutral BEM', () => {
    expect(modal).toContain('data-task-artifact-cards')
    expect(modal).toContain('<ArtifactCard')
    expect(css).toContain('.artifact-card__head')
    expect(css).toContain('.artifact-card__body')
    const html = renderToStaticMarkup(createElement(ArtifactCard, { artifact, href: '/api/v1/user/artifacts/a', transport: new KernelTransport('/api/v1') }))
    expect(html).toContain('data-artifact-card="closed"')
    expect(html).toContain('aria-expanded="false"')
    expect(html).toContain('验收报告')
    expect(html).toContain('4.0 KiB')
    expect(html).toContain('展开预览')
    expect(html).not.toContain('data-artifact-card-body')
  })
  it('expands to the renderer body and collapses again', async () => {
    const { host, unmount } = await mount(el(ArtifactCard, { artifact, href: '/a', transport: new KernelTransport('/api/v1') }))
    await fire(host.querySelector('.artifact-card__head')!, 'click')
    expect(host.querySelector('[data-artifact-card="open"]')).not.toBeNull()
    expect(host.querySelector('[data-artifact-card-body]')).not.toBeNull()
    // Renderer is lazy; assert on the fold shell rather than the suspended nested module.
    expect(host.querySelector('.artifact-card__body')).not.toBeNull()
    await fire(host.querySelector('.artifact-card__head')!, 'click')
    expect(host.querySelector('[data-artifact-card-body]')).toBeNull()
    unmount()
  })
})

describe('HARD 4 · Markdown table and code chrome', () => {
  const sample = ['```ts', 'const a = 1', '```', '', '| 甲 | 乙 |', '| --- | --- |', '| 1 | 2 |'].join('\n')
  it('uses horizontal scroll and a plain-table copy control', () => {
    const html = renderToStaticMarkup(createElement(Markdown, { text: sample }))
    expect(html).toContain('class="chat-md-table md-table-scroll"')
    expect(html).toContain('aria-label="可横向滚动的表格"')
    expect(html).toContain('aria-label="复制表格"')
    expect(html).toContain('title="复制为 Markdown"')
    expect(css).toContain('.chat-md-table.md-table-scroll { max-width: 100%; overflow-x: auto;')
    expect(markdownSource).toContain('className="md-table-wrap__foot"')
    expect(tableToMarkdown(['甲', '乙'], [['1', '2']])).toBe('| 甲 | 乙 |\n| --- | --- |\n| 1 | 2 |')
  })
  it('adds a language header and code copy to fenced blocks', () => {
    const html = renderToStaticMarkup(createElement('div', null, renderMarkdown(sample)))
    expect(html).toContain('<div class="md-code" data-lang="ts">')
    expect(html).toContain('<span class="md-code__lang">ts</span>')
    expect(html).toContain('aria-label="复制代码"')
    expect(html).toContain('<pre class="md-code__pre"><code class="md-code__text">const a = 1</code></pre>')
    expect(css).toContain('.md-code__header')
    expect(markdownSource).toContain('MD_TABLE_SCROLL_CLASS')
    for (const word of ['T3', 'Orca', 'Stop']) expect(markdownSource).not.toContain(word)
  })
})

describe('HARD 5 · diff +N/−M and work group', () => {
  it('parses only real summary hints, never invents a diff', () => {
    expect(readDiffHint(event({ summary: '修改 src/app/main.ts +12 -3' }))).toEqual({ additions: 12, deletions: 3, path: 'src/app/main.ts', failed: false, structured: false })
    expect(readDiffHint(event({ summary: '工作机领取了任务租约' }))).toBeNull()
    expect(formatDiffCount(1200)).toBe('1.2k')
    expect(formatDiffCount(12)).toBe('12')
    expect(boardCss).toContain('--pivot-diff-addition: var(--status-running)')
    expect(boardCss).toContain('--pivot-diff-deletion: var(--status-blocked)')
    expect(css).toContain('.diff-stat__addition { color: var(--pivot-diff-addition)')
    expect(css).toContain('.diff-stat__deletion { color: var(--pivot-diff-deletion)')
  })
  it('renders mono +N/−M when present and an honest unavailable shell otherwise', () => {
    const withDiff = renderToStaticMarkup(createElement(TaskTimeline, { events: [event({ summary: '修改 src/app/main.ts +12 -3' })] }))
    expect(withDiff).toContain('data-diff-stat="present"')
    expect(withDiff).toContain('+12')
    expect(withDiff).toContain('−3')
    expect(withDiff).toContain('tool-activity-card__path')
    const noDiff = renderToStaticMarkup(createElement(TaskTimeline, { events: [event()] }))
    expect(noDiff).toContain('data-diff-stat="unavailable"')
    expect(noDiff).not.toContain('+0')
    expect(timeline).toContain('<WorkGroupItems event={event} />')
  })
  it('expands the work group into an item list with failure semantics', async () => {
    const { host, unmount } = await mount(el(TaskTimeline, { events: [event({ summary: '修改 src/app/main.ts +12 -3' })] }), { settle: false })
    await act(async () => { await Promise.resolve() })
    expect(host.querySelector('[data-work-group-items]')).not.toBeNull()
    expect(host.querySelector('.work-group__path')!.textContent).toContain('src/app/main.ts')
    expect(host.querySelector('[data-diff-stat="present"]')).not.toBeNull()
    unmount()
    const failedHost = await mount(el(TaskTimeline, { events: [event({ summary: '工具执行失败' })] }), { settle: false })
    await act(async () => { await Promise.resolve() })
    expect(failedHost.host.querySelector('[data-work-group-state="failed"]')).not.toBeNull()
    expect(failedHost.host.querySelector('[data-diff-stat="unavailable"]')).not.toBeNull()
    failedHost.unmount()
  })
  it('exposes optional DiffStat fields on TaskEventDto (structured path/+N/−M)', () => {
    const dto = readFileSync(new URL('../src/contracts/execution.ts', import.meta.url), 'utf8')
    const body = dto.slice(dto.indexOf('export interface TaskEventDto'), dto.indexOf('export interface WalkerDto'))
    expect(body).toContain('readonly summary: string')
    expect(body).toContain('readonly path?: string | null')
    expect(body).toContain('readonly additions?: number | null')
    expect(body).toContain('readonly deletions?: number | null')
  })
})

describe('HARD 6 · drag-drop overlay', () => {
  it('wires enter/leave/drop with a nested counter and Chinese pill text', () => {
    expect(composerSource).toContain('dragDepth.current')
    expect(composerSource).toContain('clearDragOverlay()')
    expect(composerSource).toContain('松开以添加文件')
    expect(css).toContain('.composer-drop-overlay {')
    expect(css).toContain('border: 2px dashed')
    expect(css).toContain('.composer-drop-overlay__pill')
  })
  it('shows the dashed frame while dragging and clears on nested leave / drop', async () => {
    const { host, unmount } = await mount(el(MissionComposer, noopComposer))
    const form = host.querySelector('[data-slot="composer-host"]')!
    const drag = { dataTransfer: { types: ['Files'], files: [] } }
    expect(host.querySelector('[data-composer-drop-overlay]')).toBeNull()
    await fire(form, 'dragenter', drag)
    expect(form.className).toContain('is-drag-over')
    expect(form.attributes.get('data-composer-drag-over')).toBe('true')
    expect(host.querySelector('.composer-drop-overlay__pill')!.textContent).toContain('松开以添加文件')
    // Nested enter/leave must not clear the overlay while still inside the host.
    await fire(form, 'dragenter', drag)
    await fire(form, 'dragleave', drag)
    expect(host.querySelector('[data-composer-drop-overlay]')).not.toBeNull()
    await fire(form, 'dragleave', drag)
    expect(host.querySelector('[data-composer-drop-overlay]')).toBeNull()
    await fire(form, 'dragenter', drag)
    await fire(form, 'drop', drag)
    expect(host.querySelector('[data-composer-drop-overlay]')).toBeNull()
    expect(form.attributes.get('data-composer-drag-over')).toBeUndefined()
    unmount()
  })
})

describe('§B invariants', () => {
  it('keeps 46rem, the boardMotion rhythm and reduced-motion handling', () => {
    expect(boardCss).toContain('--pivot-chat-content-max-width: 46rem')
    expect(css).toContain('var(--pivot-cabin-w)')
    expect(css).toContain('var(--dur-fast)')
    expect(css).toContain('@media (prefers-reduced-motion: reduce)')
    const motion = readFileSync(new URL('../src/features/mission/boardMotion.tsx', import.meta.url), 'utf8')
    expect(motion).toContain('MOTION_DUR = { fast: 0.12, med: 0.18, slow: 0.24 }')
    expect(readFileSync(new URL('../src/features/mission/CardSheet.tsx', import.meta.url), 'utf8')).not.toContain('armBoardCardLayoutFlying()')
  })
  it('never puts forbidden product strings in the UI', () => {
    for (const source of [stage, modal, composerSource, markdownSource, timeline, css]) {
      // Product copy is distinct from imported component names and provenance comments.
      const copy = source.match(/>[^<>{}\n]+<|(?:aria-label|title|placeholder|alt)="[^"]+"/g) ?? []
      expect(copy.join(' ')).not.toMatch(/\bStop\b|T3|Orca|WorkBuddy|Atom/)
    }
  })
})
