/**
 * 主脑/工作机选模：目录数据源、快速搜索、状态提示与选择持久化。
 */
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import type { ModelCatalogDto, SettingsDto } from '../src/contracts/api'
import { INITIAL_STATE } from '../src/lib/store'
import { composerModelView, DEFAULT_MODEL_ID, filterComposerModels, modelMarker, persistModelChoice, selectedModel } from '../src/features/mission/composerModels'
import MissionControlStage from '../src/features/mission/MissionControlStage'
const stageSource = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')

function catalog(overrides: Partial<ModelCatalogDto> = {}): ModelCatalogDto {
  return {
    state: 'verified',
    models: [
      { id: 'workbuddy/hy4std', image_input: false, max_input_tokens: 200000 },
      { id: 'workbuddy/hy4flash', image_input: false, max_input_tokens: 200000 },
      { id: 'workbuddy/auto', image_input: false, max_input_tokens: 200000 },
    ],
    checked_at: '2026-12-07T22:00:07+08:00',
    message: '已从 Magpie 网关读取模型。',
    ...overrides,
  }
}
function settings(overrides: Partial<SettingsDto> = {}): SettingsDto {
  return {
    paused: false, model: DEFAULT_MODEL_ID, model_catalog: catalog(),
    model_console: { embed_url: '/magpie/', open_url: '/magpie/', state: 'ready', message: '本机官方工作台' },
    ui_schema: [], channels: [], ...overrides,
  }
}
function dispatchSpy() {
  return {
    saveModel: vi.fn(async () => undefined),
    savePreference: vi.fn(async () => undefined),
    refreshModels: vi.fn(async () => undefined),
  }
}

describe('pure catalog helpers', () => {
  it('reads the verified catalog only and never falls back to preference keys', () => {
    const view = composerModelView(settings())
    expect(view.models.map((m) => m.id)).toEqual(['workbuddy/hy4std', 'workbuddy/hy4flash', 'workbuddy/auto'])
    expect(view.notice).toBeNull()
    expect(composerModelView(settings({ model_catalog: catalog({ models: [] }) }))).toMatchObject({ models: [], notice: '暂无可选模型', state: 'verified' })
    expect(composerModelView(null).models).toEqual([])
    for (const state of ['unverified', 'empty', 'timeout', 'unavailable'] as const) {
      const bad = composerModelView(settings({ model_catalog: catalog({ state, models: [] }) }))
      expect(bad.models).toEqual([])
      expect(bad.notice).toBeTruthy()
    }
  })
  it('filters model ids case-insensitively and marks the current/default choice', () => {
    expect(filterComposerModels(catalog().models, 'HY4').map((m) => m.id)).toEqual(['workbuddy/hy4std', 'workbuddy/hy4flash'])
    expect(filterComposerModels(catalog().models, '  workbuddy/auto ')).toHaveLength(1)
    expect(filterComposerModels(catalog().models, 'no-such-model')).toEqual([])
    expect(modelMarker(DEFAULT_MODEL_ID, DEFAULT_MODEL_ID)).toBe(' · 已选 · 默认')
    expect(modelMarker(DEFAULT_MODEL_ID, 'workbuddy/auto')).toBe(' · 默认')
    expect(modelMarker('workbuddy/auto', 'workbuddy/auto')).toBe(' · 已选')
    expect(modelMarker('workbuddy/auto', DEFAULT_MODEL_ID)).toBe('')
  })
  it('prefers settings.model for 主脑 and keeps the worker on its preference key', () => {
    expect(selectedModel('main', settings({ model: 'workbuddy/auto' }), { 'model.main': 'old/pref' })).toBe('workbuddy/auto')
    expect(selectedModel('main', settings({ model: null }), { 'model.main': 'old/pref' })).toBe('')
    expect(selectedModel('main', null, { 'model.main': 'old/pref' })).toBe('old/pref')
    expect(selectedModel('worker', settings(), { 'model.worker': 'workbuddy/auto' })).toBe('workbuddy/auto')
  })
  it('persists 主脑 via saveModel and 工作机 via savePreference', async () => {
    const dispatch = dispatchSpy()
    persistModelChoice('main', 'workbuddy/auto', dispatch as never, () => undefined)
    await Promise.resolve()
    expect(dispatch.saveModel).toHaveBeenCalledWith('workbuddy/auto')
    await Promise.resolve()
    expect(dispatch.savePreference).toHaveBeenCalledWith('model.main', 'workbuddy/auto')
    persistModelChoice('worker', 'workbuddy/hy4flash', dispatch as never, () => undefined)
    expect(dispatch.savePreference).toHaveBeenCalledWith('model.worker', 'workbuddy/hy4flash')
    expect(dispatch.saveModel).toHaveBeenCalledTimes(1)
  })
  it('reports save failures in Chinese without throwing', async () => {
    const onError = vi.fn()
    persistModelChoice('main', 'x', { saveModel: async () => { throw new Error('boom') }, savePreference: async () => undefined } as never, onError)
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(onError).toHaveBeenCalledWith('主脑模型保存失败；请刷新目录后选择已验证的模型。')
  })
})

describe('parent wiring of live settings', () => {
  const view = { ...INITIAL_STATE, connected: true, settings: settings() }
  it('MissionControlStage forwards view.settings to the dock composer', () => {
    const html = renderToStaticMarkup(createElement(MissionControlStage, { view, dispatch: {} as never, theme: 'light-frost' }))
    expect(html).not.toContain('data-left-dispatch')
    expect(stageSource).toContain('savePreference={dispatch.savePreference}')
    expect(stageSource).toContain('state={view}')
    const host = readFileSync(new URL('../src/features/mission/OrcaChatHost.tsx', import.meta.url), 'utf8')
    expect(host).toContain('composerModelView(state.settings)')
    expect(host).toContain("savePreference('model.worker', value || null)")
  })
})
