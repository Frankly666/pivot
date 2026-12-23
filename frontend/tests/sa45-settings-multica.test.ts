/** SA-45 · Multica settings chrome: full-page shell, AppearanceTab IA, CSS island. */
import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin
import { readFileSync } from 'node:fs'
import SettingsModal from '../src/features/settings/SettingsModal'
import SchemaSettingsPane from '../src/features/settings/SchemaSettingsPane'
import SafetySettingsPane from '../src/features/settings/SafetySettingsPane'
import {
  SettingsCard,
  SettingsRow,
  SettingsScopeBadge,
  SettingsSection,
  SettingsTab,
} from '../src/features/settings/settingsChrome'
import { SETTINGS_PANES } from '../src/registry/settings'
import { INITIAL_STATE } from '../src/lib/store'

const settingsCss = readFileSync(new URL('../src/styles/settings-multica.css', import.meta.url), 'utf8')
const settingsBaseSrc = readFileSync(new URL('../src/features/settings/settingsBaseStyles.ts', import.meta.url), 'utf8')
const settingsRegistrySrc = readFileSync(new URL('../src/registry/settings.ts', import.meta.url), 'utf8')
const pluginsRegistrySrc = readFileSync(new URL('../src/registry/plugins.ts', import.meta.url), 'utf8')
const missionCss = readFileSync(new URL('../src/styles/mission.css', import.meta.url), 'utf8')
const main = readFileSync(new URL('../src/main.tsx', import.meta.url), 'utf8')
const modalSrc = readFileSync(new URL('../src/features/settings/SettingsModal.tsx', import.meta.url), 'utf8')
const chromeSrc = readFileSync(new URL('../src/features/settings/settingsChrome.tsx', import.meta.url), 'utf8')
const appShellSrc = readFileSync(new URL('../src/features/shell/AppShell.tsx', import.meta.url), 'utf8')
const appearanceSrc = readFileSync(new URL('../src/features/settings/SchemaSettingsPane.tsx', import.meta.url), 'utf8')
const releaseUpdateSrc = readFileSync(new URL('../src/features/settings/ReleaseUpdate.tsx', import.meta.url), 'utf8')

const noopDispatch = {
  setTheme: () => undefined,
  setPaused: async () => undefined,
  savePreference: async () => undefined,
  saveUiSetting: async () => undefined,
} as never

describe('SA-45 · Multica settings chrome shell', () => {
  it('keeps registry panes and Multica nav groups only for real panes', () => {
    // 内建顺序与默认项固定，扩展项可按 order 插入；标识唯一、分组覆盖全部注册项。
    const builtin = ['appearance', 'executors', 'safety', 'capabilities']
    const ids = SETTINGS_PANES.map((p) => p.id)
    expect(ids.filter(id => builtin.includes(id))).toEqual(builtin)
    expect(ids[0]).toBe('appearance')
    expect(new Set(ids).size).toBe(ids.length)
    expect(SETTINGS_PANES.map(p => p.order)).toEqual([...SETTINGS_PANES].map(p => p.order).sort((a, b) => a - b))
    const personal = SETTINGS_PANES.filter(p => p.group === 'personal').map(p => p.id)
    const workspace = SETTINGS_PANES.filter(p => p.group === 'workspace').map(p => p.id)
    expect(personal.filter(id => builtin.includes(id))).toEqual(['appearance', 'safety'])
    expect(workspace.filter(id => builtin.includes(id))).toEqual(['executors', 'capabilities'])
    expect([...personal, ...workspace].sort()).toEqual([...ids].sort())
    expect(SETTINGS_PANES.every(p => Boolean(p.title) && Boolean(p.keywords) && Boolean(p.pane))).toBe(true)
    const html = renderToStaticMarkup(createElement(SettingsModal, {
      view: INITIAL_STATE, dispatch: noopDispatch, theme: 'light', onClose: () => undefined,
    }))
    for (const p of SETTINGS_PANES) expect(html).toContain(p.title)
    expect(modalSrc).toContain('data-mc="settings"')
    expect(modalSrc).not.toContain('billing')
    expect(modalSrc).not.toContain('MembersTab')
  })

  it('renders Multica full-page shell: search, grouped nav, page header — no modal scrim', () => {
    const html = renderToStaticMarkup(createElement(SettingsModal, {
      view: INITIAL_STATE,
      dispatch: noopDispatch,
      theme: 'light',
      onClose: () => undefined,
      initialPane: 'appearance',
    }))
    expect(html).toContain('data-mc="settings"')
    expect(html).toContain('settings-page')
    expect(html).not.toContain('pivot-modal-backdrop')
    expect(html).not.toContain('aria-modal')
    expect(html).toContain('settings-page__nav')
    expect(html).toContain('settings-page__search-input')
    expect(html).toContain('settings-navigation')
    expect(html).toContain('mc-settings-nav-group')
    expect(html).toContain('个人')
    expect(html).toContain('工作台')
    expect(html).toContain('外观')
    expect(html).toContain('执行器与模型')
    expect(html).toContain('工具与技能')
    expect(html).toContain('安全与记忆')
    expect(html).toContain('aria-label="设置路径"')
    expect(html).toContain('aria-current="page"')
    expect(html).toContain('返回工作区')
    expect(html).not.toContain('所有更改已自动保存')
  })

  it('AppShell mounts settings as full page panel, not overlay dialog', () => {
    expect(appShellSrc).toContain('sa41-card--settings')
    expect(appShellSrc).toContain('Multica full-page settings')
    expect(appShellSrc).not.toMatch(/settingsOpen \? \(\s*<Suspense[\s\S]*SettingsModalHost[\s\S]*\) : null/)
  })

  it('keeps version details and the single manual update entry in settings', () => {
    expect(modalSrc).toContain('{(!isCloud() || isIntranetHttp()) && <ReleaseStatus />}')
    expect(modalSrc.match(/<ReleaseStatus \/>/g)).toHaveLength(1)
    expect(modalSrc.match(/<ReleaseUpdate settings \/>/g)).toHaveLength(1)
    expect(releaseUpdateSrc).toContain('className="pivot-update-trigger is-settings"')
    expect(releaseUpdateSrc).not.toContain('className="pivot-update-trigger"')
    expect(releaseUpdateSrc).toContain('重新检查')
    expect(releaseUpdateSrc).toContain('更新并重启')
  })

  it('ports settings-layout helpers; content pad 32/40; nav min-height 32; no mission 36px win', () => {
    expect(chromeSrc).toContain('settings-layout.tsx')
    expect(main).not.toContain("import './styles/settings-multica.css'")
    expect(settingsBaseSrc).toContain("import '../../styles/settings-multica.css'")
    expect(pluginsRegistrySrc).toContain('loadSettingsBase()')
    expect(settingsRegistrySrc).toContain('loadSettingsModal')
    expect(settingsCss).toContain('--mc-settings-nav-column-w: clamp(216px, 18vw, 274px)')
    expect(settingsCss).toContain('padding: 32px 40px')
    expect(settingsCss).toContain('min-height: 32px')
    expect(settingsCss).toContain('height: 32px; /* h-8 */')
    expect(settingsCss).not.toContain('1100px')
    expect(settingsCss).not.toContain('720px')
    expect(settingsCss).not.toContain('@apply')
    expect(missionCss).not.toMatch(/\.settings-nav-item \{[^}]*height:\s*36px/)
    expect(missionCss).toContain('min-height: 32px')

    const section = renderToStaticMarkup(createElement(SettingsSection, {
      title: '颜色', description: 'desc', anchor: 'color', children: createElement('div', null, 'body'),
    }))
    expect(section).toContain('mc-settings-section')
    expect(section).toContain('data-settings-anchor="color"')

    const card = renderToStaticMarkup(createElement(SettingsCard, {
      children: createElement(SettingsRow, { label: '行', description: '说明', children: 'ctrl' }),
    }))
    expect(card).toContain('mc-settings-card')
    expect(card).toContain('mc-settings-row')

    const badge = renderToStaticMarkup(createElement(SettingsScopeBadge, { scope: 'device' }))
    expect(badge).toContain('mc-settings-scope')
    expect(badge).toContain('本机')

    const tab = renderToStaticMarkup(createElement(SettingsTab, {
      title: '外观', scope: 'device', children: createElement('div', null, 'x'),
    }))
    expect(tab).toContain('mc-settings-tab__title')
  })

  it('Appearance IA: SegmentedToggle mode + ThemeSwatch picker + import — no six-card grid', () => {
    expect(appearanceSrc).toContain('SegmentedToggle')
    expect(appearanceSrc).not.toContain('ThemeSwatch')
    expect(appearanceSrc).not.toContain('BUILT_IN_THEMES')
    expect(appearanceSrc).not.toContain('appearance-grid')
    expect(appearanceSrc).not.toContain('appearance-card')
    expect(appearanceSrc).not.toContain('THEME_CARDS')

    const appearance = renderToStaticMarkup(createElement(SchemaSettingsPane, {
      view: {
        ...INITIAL_STATE,
        settings: {
          paused: false,
          model: null,
          model_catalog: { state: 'unverified', models: [], checked_at: null, message: '' },
          model_console: { state: 'unconfigured', embed_url: null, open_url: null, message: '' },
          ui_schema: [{ key: 'custom_limit', schema: { title: '并发上限', description: '5', type: 'number' } }],
          channels: [],
        },
      },
      dispatch: noopDispatch,
      theme: 'light',
    }))
    expect(appearance).toContain('mc-settings-tab')
    expect(appearance).toContain('mc-settings-section')
    expect(appearance).toContain('颜色')
    expect(appearance).toContain('模式')
    expect(appearance).toContain('mc-segmented')
    expect(appearance).toContain('黑白中性配色')
    expect(appearance).not.toContain('data-theme-swatch')
    expect(appearance).not.toContain('霜玻璃')
    expect(appearance).not.toContain('界面材质')
    expect(appearance).toContain('并发上限')
    expect(appearance).toContain('界面参数')
    expect(appearance).not.toContain('appearance-card__name')
  })

  it('wraps safety panes in Multica sections without inventing Multica-only tabs', () => {
    const safety = renderToStaticMarkup(createElement(SafetySettingsPane, {
      view: { ...INITIAL_STATE, connected: true, paused: false, preferences: {} },
      dispatch: noopDispatch,
      theme: 'light',
    }))
    expect(safety).toContain('接收新任务')
    expect(safety).toContain('mc-settings-row')
    expect(safety).toContain('用户偏好')
  })

  it('does not rewrite SA-44 / ExecutorsPane content in this tip', () => {
    expect(modalSrc).not.toContain('WorkPanel')
    const exec = readFileSync(new URL('../src/features/settings/ExecutorsPane.tsx', import.meta.url), 'utf8')
    expect(exec.length).toBeGreaterThan(100)
  })
})
