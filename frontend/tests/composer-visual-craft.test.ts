/**
 * 输入舱 / 选模弹层的展示材质：只用 tokens，保留 46rem 舱与 catalog 选模逻辑。
 * 静态断言覆盖追加在 mission.css 末尾的 craft 覆盖段与组件 class 钩子。
 */
import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import { MissionComposer } from '../src/features/mission/MissionComposer'
import { ComposerMenu } from '../src/features/mission/ComposerMenu'

const css = readFileSync(new URL('../src/styles/mission.css', import.meta.url), 'utf8')
const tokens = readFileSync(new URL('../src/styles/tokens.css', import.meta.url), 'utf8')
const layoutTokens = readFileSync(new URL('../src/styles/layout-tokens.css', import.meta.url), 'utf8')
const chatTokens = readFileSync(new URL('../src/styles/board-motion.css', import.meta.url), 'utf8')
const composer = readFileSync(new URL('../src/features/mission/MissionComposer.tsx', import.meta.url), 'utf8')
const menu = readFileSync(new URL('../src/features/mission/ComposerMenu.tsx', import.meta.url), 'utf8')
const craft = css.slice(css.indexOf('/* ───── Composer + picker material craft'))

const noopComposer: Parameters<typeof MissionComposer>[0] = {
  connected: true, activeTurnId: null, seedText: '', tasks: [], preferences: {},
  transport: { attachmentPreview: () => '' },
  onUpload: async () => ({ handle: 'h', title: 't', media_type: 'text/plain' as const, size: 1 }),
  onSend: async () => ({ message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: 't', status: 'pending' as const, duplicate: false }),
  onConfigureModel: () => undefined,
}

describe('cabin material', () => {
  it('keeps the craft overrides appended after the original composer section', () => {
    expect(craft.length).toBeGreaterThan(1000)
    expect(css.indexOf('/* ───── 3. Floating composer capsule ───── */')).toBeLessThan(css.indexOf('/* ───── Composer + picker material craft'))
    expect(css).toMatch(/\.dock \{[^}]*width: min\(var\(--pivot-cabin-w\), 100%\)/)
    expect(css).toMatch(/\.mission-composer__submit \{[^}]*background: var\(--cta\)/)
    expect(tokens).toContain('--cta: var(--theme-ink);')
  })
  it('uses a translucent frosted surface with a real blur and a solid fallback', () => {
    expect(craft).toContain('--cabin-glass: color-mix(in srgb, color-mix(in srgb, var(--surface) 82%, var(--canvas) 18%) 78%, transparent)')
    expect(craft).toContain('--cabin-glass-blur: blur(12px) saturate(1.14)')
    expect(craft).toContain('--cabin-glass-solid: var(--surface)')
    expect(craft).toContain('@supports ((-webkit-backdrop-filter: blur(1px)) or (backdrop-filter: blur(1px)))')
    expect(craft).toMatch(/\.dock \{[^}]*background: var\(--cabin-glass-solid\)/)
    expect(craft).toMatch(/\.dock \{[^}]*box-shadow: inset 0 0 0 1px var\(--cabin-glass-line\)/)
    expect(craft).toContain('.dock:focus-within')
    expect(craft).toContain('0 0 0 3px var(--focus-halo)')
    expect(tokens).toMatch(/--shadow-dock: [^;]*18px 44px -18px/)
  })
  it('never writes theme colour literals into the craft overrides', () => {
    expect(craft).not.toMatch(/#[0-9a-fA-F]{3,8}\b/)
    expect(craft).not.toMatch(/rgba?\(/)
    expect(craft).not.toMatch(/data-theme='dark/)
    for (const word of ['T3', 'Orca', 'Stop', 't3code']) expect(craft).not.toContain(word)
  })
})

describe('toolbar hierarchy', () => {
  it('keeps 12px quiet pills, selected wash on aria-expanded, and the ink send circle', () => {
    expect(craft).toMatch(/\.mission-composer__add-btn, \.mission-composer__model \{[^}]*font-size: 12px/)
    expect(craft).toMatch(/\.mission-composer__add-btn, \.mission-composer__model \{[^}]*background: transparent/)
    expect(craft).toContain(".mission-composer__model[aria-expanded='true']")
    expect(craft).toContain('--cabin-row-selected')
    expect(craft).toContain('--cabin-row-hover')
    expect(craft).toMatch(/\.mission-composer__submit \{[^}]*width: 28px; height: 28px/)
    expect(craft).not.toContain('--accent)')
    const html = renderToStaticMarkup(createElement(MissionComposer, noopComposer))
    expect(html).toContain('mission-composer__submit')
    expect(html).toContain('mission-composer__add-btn')
    expect(html).toContain('aria-expanded="false"')
    expect(html).not.toContain('Stop')
  })
})

describe('picker and @/+ menu material', () => {
  it('is a frosted radius-10 panel with a deep soft drop and scale-in', () => {
    expect(craft).toMatch(/\.mission-composer__menu, \.mission-composer__picker \{[^}]*border-radius: var\(--radius-lg\)/)
    expect(craft).toContain('--shadow-pop')
    expect(craft).toContain('cabin-menu-in')
    expect(craft).toContain('scale(0.98)')
    expect(tokens).toMatch(/--shadow-pop: [^;]*16px 40px -18px/)
    expect(craft).toMatch(/@media \(prefers-reduced-motion: reduce\)/)
  })
  it('uses an underline search field with an icon, never a second bordered box', () => {
    expect(craft).toMatch(/\.mission-composer__menu-search \{[^}]*border-bottom: 1px solid var\(--cabin-glass-line\)/)
    expect(craft).toMatch(/\.mission-composer__menu-search \{[^}]*border: 0;/)
    expect(craft).toContain('.mission-composer__menu-search:focus-within')
    expect(craft).toContain('--focus-ring')
    expect(craft).toContain('.mission-composer__picker-list {')
    expect(craft).toContain('.mission-composer__menu-search {\n  gap: 7px;\n  flex-shrink: 0;') // fixed search row
    expect(css).toMatch(/\.mission-composer__picker-list \{[^}]*overflow-y: auto/) // scrolling list from the original rules
    const menuHtml = renderToStaticMarkup(createElement(ComposerMenu, { tasks: [], onAttach: () => undefined, onTarget: () => undefined }))
    expect(menuHtml).not.toContain('mission-composer__menu-search')
    expect(menu).toContain('mission-composer__search-icon')
    expect(composer).toContain('mission-composer__search-icon')
    expect(composer).toContain('mission-composer__picker-search')
  })
  it('gives rows hover / current / marker hierarchy without touching catalog logic', () => {
    expect(composer).toContain('modelMarker(model.id, currentModel)')
    expect(composer).toContain('currentModel === model.id ? \'is-current\'')
    expect(craft).toContain('.mission-composer__picker-list > button.is-current')
    expect(craft).toContain('.mission-composer__picker-label')
    expect(craft).toContain('--cabin-row-hover')
    expect(composer).toContain('mission-composer__picker-list')
    expect(composer).toContain('filterComposerModels')
    expect(composer).toContain('下发指令，@ 引用任务，/ 快捷操作…')
  })
})

describe('chat presentation transplant', () => {
  it('aligns the cabin to the donor 46rem axis and neutral composer slots', () => {
    expect(layoutTokens).toContain('--pivot-cabin-w: 46rem;')
    expect(chatTokens).toContain('--pivot-chat-content-max-width: 46rem')
    expect(chatTokens).toContain('--pivot-shadow-composer: 0 1px 2px rgb(0 0 0 / 5%)')
    expect(chatTokens).toContain('--pivot-glass-blur: 12px')
    expect(css).toContain(".mission-composer-dock[data-slot='composer-shell']")
    expect(css).toContain('border-radius: var(--pivot-radius-2xl)')
    expect(css).toContain('.mission-composer__model.is-main.is-picker-open')
    expect(css).toContain('.chat-content-lane { width: 100%; max-width: var(--pivot-chat-content-max-width)')
    expect(composer).toContain('data-slot="composer-shell"')
    expect(composer).toContain('data-slot="composer-host"')
    for (const word of ['T3', 'Orca', 'Stop']) expect(css).not.toContain(word)
  })
  it('uses a rounded-2xl message-surface user bubble and a colourless assistant markdown row', () => {
    expect(css).toMatch(/\.turn__bubble \{[^}]*max-width: 80%/)
    expect(css).toMatch(/\.turn__bubble \{[^}]*background: var\(--pivot-message-surface\)/)
    expect(css).toMatch(/\.turn__reply \{[^}]*background: transparent/)
    expect(css).toContain('.chat-markdown > :first-child')
    expect(css).toContain('.mission-composer__picker-list { max-height: 240px; }')
    expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\)/)
    const html = renderToStaticMarkup(createElement(MissionComposer, noopComposer))
    expect(html).not.toContain('停止')
  })
})
