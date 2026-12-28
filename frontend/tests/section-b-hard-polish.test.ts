/** §B HARD rework (SA-19): single CSS defs, assistant copy, artifact folds, Markdown chrome,
 * diff/work-group shells and the drag overlay. Static file assertions + React 19 client harness. */
import { describe, expect, it, vi } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import { el, fire, mount } from './interactionHarness'
import { CopyButton } from '../src/features/mission/CopyButton'
import { Markdown, renderMarkdown, tableToMarkdown } from '../src/lib/markdown'

const css = readFileSync(new URL('../src/styles/mission.css', import.meta.url), 'utf8')
const boardCss = readFileSync(new URL('../src/styles/board-motion.css', import.meta.url), 'utf8')
const stage = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')
const markdownSource = readFileSync(new URL('../src/lib/markdown.tsx', import.meta.url), 'utf8')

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
  it('keeps neutral BEM artifact card rules in mission.css', () => {
    expect(css).toContain('.artifact-card__head')
    expect(css).toContain('.artifact-card__body')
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
    expect(html).toContain('<pre class="md-code__pre"><code class="md-code__text">')
    expect(html).toContain('data-md-tok="kw"')
    expect(html.replace(/<[^>]+>/g, '')).toContain('const a = 1')
    expect(css).toContain('.md-code__header')
    expect(markdownSource).toContain('MD_TABLE_SCROLL_CLASS')
    for (const word of ['T3', 'Orca', 'Stop']) expect(markdownSource).not.toContain(word)
  })
})

describe('HARD 5 · diff +N/−M and work group', () => {
  it('keeps diff addition/deletion token bindings', () => {
    expect(boardCss).toContain('--pivot-diff-addition: var(--status-running)')
    expect(boardCss).toContain('--pivot-diff-deletion: var(--status-blocked)')
    expect(css).toContain('.diff-stat__addition { color: var(--pivot-diff-addition)')
    expect(css).toContain('.diff-stat__deletion { color: var(--pivot-diff-deletion)')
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
  it('keeps drag-drop overlay rules in mission.css', () => {
    expect(css).toContain('.composer-drop-overlay {')
    expect(css).toContain('border: 2px dashed')
    expect(css).toContain('.composer-drop-overlay__pill')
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
    for (const source of [stage, markdownSource, css]) {
      // Product copy is distinct from imported component names and provenance comments.
      const copy = source.match(/>[^<>{}\n]+<|(?:aria-label|title|placeholder|alt)="[^"]+"/g) ?? []
      expect(copy.join(' ')).not.toMatch(/\bStop\b|T3|Orca|WorkBuddy|Atom/)
    }
  })
})
