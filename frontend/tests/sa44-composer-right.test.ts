/** SA-44 REWORK · composer → right drawer, left tree reserved, REAL Multica source port. */
import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import { WorkPanel, PageHeader } from '../src/features/shell/MulticaChrome'
import { requestGlobalDispatch, subscribeGlobalDispatch, registerGlobalComposerFocus } from '../src/features/mission/globalDispatch'
import { composerFocusFor } from '../src/vendor/multica/product/composer-focus'
import { countMissionBuckets } from '../src/lib/missionCounts'
import { buildMissionProjection } from '../src/features/mission/missionProjection'

const stage = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')
const chrome = [
  '../src/features/shell/MulticaChrome.tsx',
  '../src/features/shell/MulticaChromeRail.tsx',
  '../src/features/shell/MulticaChromeWorkPanel.tsx',
  '../src/features/shell/MulticaChromeWorkOptions.tsx',
  '../src/features/shell/MulticaChromePageHeader.tsx',
  '../src/features/shell/multicaChromeTypes.ts',
].map(path => readFileSync(new URL(path, import.meta.url), 'utf8')).join('\n')
const appShell = readFileSync(new URL('../src/features/shell/AppShell.tsx', import.meta.url), 'utf8')
const shellCss = readFileSync(new URL('../src/styles/multica-shell.css', import.meta.url), 'utf8')
const portCss = readFileSync(new URL('../src/vendor/multica/multica-port.css', import.meta.url), 'utf8')
const utilitiesCss = readFileSync(new URL('../src/vendor/multica/multica-utilities.css', import.meta.url), 'utf8')
const column = readFileSync(new URL('../src/features/mission/MissionBoardColumn.tsx', import.meta.url), 'utf8')
const main = readFileSync(new URL('../src/main.tsx', import.meta.url), 'utf8')
const focus = readFileSync(new URL('../src/features/mission/globalDispatch.ts', import.meta.url), 'utf8')
const extractor = readFileSync(new URL('../scripts/extractMulticaUtilities.py', import.meta.url), 'utf8')

describe('SA-44 REWORK · IA 钉死: right drawer owns all conversation input', () => {
  it('work panel has one quick dispatch field and omits an empty project list', () => {
    const html = renderToStaticMarkup(createElement(WorkPanel, {
      items: [], counts: countMissionBuckets([]), projection: buildMissionProjection([]), onSendMessage: async () => { throw new Error('render-only') },
      activeView: 'all_issues', onSelectView: () => undefined, activeProjectId: null,
      onSelectProject: () => undefined, onOpenDetail: () => undefined, peekedId: null,
    }))
    expect(html).not.toContain('mc-panel__dispatch')
    expect(html).not.toContain('data-left-dispatch')
    // HY4 D: the 工作 sidebar owns the bottom input now — the SAME donor
    // MulticaCommentComposer used by the right drawer. Only the narrow rail input is gone.
    expect((html.match(/<textarea/g) ?? []).length).toBe(1)
    expect(html).toContain('class="mc-panel__footer"')
    expect(html).toContain('class="quick-dispatch"')
    expect(html).not.toContain('mission-composer')
    expect(html).toContain('mc-panel__body')
    expect(html).toContain('视图')
    expect(html).not.toContain('项目')
    expect(shellCss).not.toContain('.mc-panel__dispatch {')
    expect(chrome).not.toContain('data-left-dispatch')
    expect(stage).not.toContain('data-left-dispatch')
    expect(column).not.toContain('.mc-panel__dispatch textarea')
    expect(appShell).not.toContain('.mc-panel__dispatch textarea')
  })
  it('opens the Super Agent drawer from the sidebar, not a duplicate running-column shortcut', () => {
    expect(stage).toContain('<OrcaChatHost')
    expect(stage).toContain('subscribeGlobalDispatch(openGlobalDrawer)')
    expect(stage).toContain('data-right-drawer')
    expect(chrome).toContain('onExpand={onOpenDispatch}')
    expect(stage).toContain('onOpenDispatch={openFullDispatch}')
    expect(appShell).toContain('requestGlobalDispatch()')
    expect(column).not.toContain('requestGlobalDispatch')
    const header = renderToStaticMarkup(createElement(PageHeader, {
      title: '全部任务', counts: countMissionBuckets([]), connected: true, paused: false, onlineWorkers: 0, workerTotal: 0,
    }))
    expect(header).not.toContain('aria-label="快捷派活"')
  })
  it('queues focus until the composer mounts (composer-focus.ts registry)', () => {
    const opened: string[] = []
    const unsub = subscribeGlobalDispatch(() => opened.push('open'))
    requestGlobalDispatch()
    expect(opened).toEqual(['open'])
    expect(composerFocusFor('global')).toBeNull()
    let focused = 0
    const unregister = registerGlobalComposerFocus('global', () => { focused += 1 })
    expect(focused).toBe(1)
    expect(composerFocusFor('global')).not.toBeNull()
    unregister()
    unsub()
    expect(focus).toContain('pendingFocus')
    expect(focus).toContain('composerFocusFor')
  })
  it('keeps MissionControlStage free of an inline composer prop', () => {
    expect(stage).not.toContain('composer={')
  })
})

describe('SA-44 REWORK · REAL Multica source port (no hand-authored CSS)', () => {
  it('vendors the donor TSX and extracted donor CSS', () => {
    expect(portCss).toContain("multica-utilities.css")
    expect(portCss).toContain("styles/tokens.css")
    expect(portCss).toContain('sa44-port-bridge.css')
    expect(main).toContain("import './vendor/multica/multica-port.css'")
    expect(main).not.toContain('sa44-activity-feed.css')
    expect(extractor).toContain('apps_web_app_globals_css_1igg3k2-ikub5._.single.css')
    expect(utilitiesCss).toContain('.text-caption {')
    expect(utilitiesCss).toContain('.max-md\\:px-3')
    expect(utilitiesCss).toContain('.disabled\\:opacity-100')
    expect(utilitiesCss).toContain('.animate-in')
    expect(utilitiesCss).toContain('.rich-text-editor') // multica-components.css
    // SA-58: donor CommentCard's !py-0 / !gap-0 must beat Card py-4 / gap-4.
    expect(extractor).toContain('!py-0 !gap-0')
    expect(utilitiesCss).toContain('.\\!py-0 {')
    expect(utilitiesCss).toContain('padding-block: calc(var(--spacing) * 0) !important')
    expect(utilitiesCss).toContain('.\\!gap-0 {')
    expect(utilitiesCss).toContain('gap: calc(var(--spacing) * 0) !important')
  })
})
