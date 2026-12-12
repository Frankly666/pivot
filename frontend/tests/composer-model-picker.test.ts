/**
 * 主脑/工作机选模：目录数据源、快速搜索、状态提示与选择持久化。
 * Node 环境用 interactionHarness 里的 React 19 客户端 harness 做真实点击/输入。
 */
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import type { ConsoleDispatch } from '../src/registry/types'
import type { MessageReceiptDto, ModelCatalogDto, SettingsDto, WorkItemDto } from '../src/contracts/api'
import { INITIAL_STATE } from '../src/lib/store'
import { KernelTransport } from '../src/lib/transport'
import { composerModelView, DEFAULT_MODEL_ID, filterComposerModels, modelMarker, persistModelChoice, selectedModel } from '../src/features/mission/composerModels'
import MissionControlStage from '../src/features/mission/MissionControlStage'
const stageSource = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')
import { MissionTaskModal } from '../src/features/mission/MissionTaskModal'
import { el, fire, fireDocument, mount, type } from './interactionHarness'

const { MissionComposer } = await import('../src/features/mission/MissionComposer')

const receipt: MessageReceiptDto = { message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: 't', status: 'pending', duplicate: false }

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
function composerProps(overrides: Record<string, unknown> = {}) {
  return {
    connected: true, activeTurnId: null, seedText: '', tasks: [], preferences: {}, settings: settings(),
    dispatch: dispatchSpy() as unknown as ConsoleDispatch,
    transport: { attachmentPreview: () => '' },
    onUpload: async () => ({ handle: 'h', title: 't', media_type: 'text/plain' as const, size: 1 }),
    onSend: async () => receipt, onConfigureModel: vi.fn(),
    ...overrides,
  }
}
const buttons = (host: { querySelectorAll: (selector: string) => unknown[] }) => host.querySelectorAll('button') as unknown as { textContent: string; className: string }[]
const byText = (host: { querySelectorAll: (selector: string) => unknown[] }, text: string) => (host.querySelectorAll('button') as unknown as { textContent: string }[]).find((node) => node.textContent.includes(text))!
const items = (host: { querySelectorAll: (selector: string) => unknown[] }) => host.querySelectorAll('[role="menuitem"]') as unknown as { textContent: string; className: string }[]
const openPicker = async (host: { querySelectorAll: (selector: string) => unknown[] }, kind: '主脑' | '工作机') => {
  await fire(byText(host, kind) as never, 'click')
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

describe('composer picker behaviour', () => {
  it('lists live catalog models, not the empty model.available.* preferences, and shows 已选/默认', async () => {
    const props = composerProps({ preferences: { 'model.available.stale': '旧模型', 'model.main': '旧模型' } })
    const { host } = await mount(el(MissionComposer, props))
    await openPicker(host, '主脑')
    const picker = host.querySelector('.mission-composer__picker')!
    expect(picker).toBeTruthy()
    expect(host.querySelector('.mission-composer__picker-current')!.textContent).toContain(DEFAULT_MODEL_ID)
    expect(items(host).map((n) => n.textContent)).toEqual([
      `${DEFAULT_MODEL_ID} · 已选 · 默认`,
      'workbuddy/hy4flash',
      'workbuddy/auto',
    ])
    expect(items(host).map((n) => n.textContent).join()).not.toContain('旧模型')
    expect(host.querySelector('.mission-composer__picker-list')).toBeTruthy()
    expect(host.querySelector('.mission-composer__menu-search')).toBeTruthy()
  })

  it('drops the model workbench entry and searches without losing the scroll list', async () => {
    const props = composerProps()
    const { host } = await mount(el(MissionComposer, props))
    await openPicker(host, '工作机')
    expect(items(host).some((n) => n.textContent.includes('打开主脑模型工作台…'))).toBe(false)
    expect(props.onConfigureModel).not.toHaveBeenCalled()
    expect(items(host).map((n) => n.textContent)).toContain(`${DEFAULT_MODEL_ID} · 默认`)
    const input = host.querySelector('input[aria-label="搜索模型"]') ?? host.querySelector('.mission-composer__picker-search input')!
    await type(input, 'HY4FLASH')
    expect(items(host).map((n) => n.textContent)).toEqual(['workbuddy/hy4flash'])
    expect(host.querySelector('.mission-composer__picker-list')).toBeTruthy()
    await type(input, '没有这个模型')
    expect(items(host)).toHaveLength(0)
    expect(host.querySelector('.mission-composer__picker-list')!.textContent).toContain('没有匹配的模型')
    await openPicker(host, '主脑')
    expect(items(host).map((n) => n.textContent)).toContain(`${DEFAULT_MODEL_ID} · 已选 · 默认`)
  })

  it('persists 主脑 through saveModel (PUT /user/settings {model}) with preference fallback sync', async () => {
    const spy = dispatchSpy()
    const props = composerProps({ dispatch: spy as unknown as ConsoleDispatch })
    const { host } = await mount(el(MissionComposer, props))
    await openPicker(host, '主脑')
    await fire(byText(host, 'workbuddy/auto') as never, 'click')
    expect(spy.saveModel).toHaveBeenCalledWith('workbuddy/auto')
    await Promise.resolve()
    expect(spy.savePreference).toHaveBeenCalledWith('model.main', 'workbuddy/auto')
    expect(host.querySelector('.mission-composer__picker')).toBeNull()
  })

  it('persists 工作机 through savePreference only and never calls saveModel', async () => {
    const spy = dispatchSpy()
    const props = composerProps({ dispatch: spy as unknown as ConsoleDispatch })
    const { host } = await mount(el(MissionComposer, props))
    await openPicker(host, '工作机')
    await fire(byText(host, 'workbuddy/hy4flash') as never, 'click')
    expect(spy.savePreference).toHaveBeenCalledWith('model.worker', 'workbuddy/hy4flash')
    expect(spy.saveModel).not.toHaveBeenCalled()
    expect(host.querySelector('.mission-composer__picker')).toBeNull()
  })

  it('handles missing / unverified catalogs in Chinese and offers a light refresh for 主脑', async () => {
    for (const [state, expected] of [['unverified', '未验证'], ['timeout', '超时'], ['unavailable', '暂不可用'], ['empty', '为空']] as const) {
      const spy = dispatchSpy()
      const { host, unmount } = await mount(el(MissionComposer, composerProps({ settings: settings({ model_catalog: catalog({ state, models: [] }) }), dispatch: spy as unknown as ConsoleDispatch })))
      await openPicker(host, '主脑')
      expect(items(host).map((n) => n.textContent)).toEqual(['刷新目录'])
      expect(host.querySelector('.mission-composer__picker')!.textContent).toContain(expected)
      await fire(byText(host, '刷新目录') as never, 'click')
      expect(spy.refreshModels).toHaveBeenCalledTimes(1)
      unmount()
    }
    const empty = await mount(el(MissionComposer, composerProps({ settings: null })))
    await openPicker(empty.host, '工作机')
    expect(empty.host.querySelector('.mission-composer__picker')!.textContent).toContain('正在读取模型目录')
    expect(items(empty.host)).toHaveLength(0)
  })

  it('shows 暂无可选模型 for a verified empty catalog and no competitor words', async () => {
    const { host } = await mount(el(MissionComposer, composerProps({ settings: settings({ model_catalog: catalog({ models: [] }) }) })))
    await openPicker(host, '主脑')
    expect(host.querySelector('.mission-composer__picker')!.textContent).toContain('暂无可选模型')
    for (const word of ['T3', 'Orca', 'Stop']) expect(buttons(host).map((n) => n.textContent).join()).not.toContain(word)
    expect(items(host)).toHaveLength(0)
  })

  it('labels the buttons from settings.model and the worker preference', async () => {
    const { host } = await mount(el(MissionComposer, composerProps({ preferences: { 'model.worker': 'workbuddy/auto' } })))
    const labels = buttons(host).map((n) => n.textContent)
    expect(labels.some((t) => t.includes('主脑 · hy4std'))).toBe(true)
    expect(labels.some((t) => t.includes('工作机 · auto'))).toBe(true)
  })
})


describe('picker open/close (donor footer popup behaviour)', () => {
  it('closes on an outside pointerdown, but a press on a trigger still toggles', async () => {
    const { host } = await mount(el(MissionComposer, composerProps()))
    await openPicker(host, '主脑')
    expect(host.querySelector('.mission-composer__picker')).toBeTruthy()
    await fireDocument('pointerdown', host.querySelector('textarea')!)
    expect(host.querySelector('.mission-composer__picker')).toBeNull()
    await openPicker(host, '主脑')
    expect(host.querySelector('.mission-composer__picker')).toBeTruthy()
    // A pointerdown on the main trigger is excluded, so the click toggles closed.
    await fire(byText(host, '主脑') as never, 'pointerdown')
    await fire(byText(host, '主脑') as never, 'click')
    expect(host.querySelector('.mission-composer__picker')).toBeNull()
  })

  it('Esc is captured first: closes the picker, clears modelQuery and keeps the draft', async () => {
    const { host } = await mount(el(MissionComposer, composerProps()))
    const area = host.querySelector('textarea')!
    await type(area, '保留这段历史草稿')
    await openPicker(host, '主脑')
    await type(host.querySelector('input[aria-label="搜索模型"]')!, 'HY4FLASH')
    expect(items(host).map((n) => n.textContent)).toEqual(['workbuddy/hy4flash'])
    const event = await fireDocument('keydown', area, { key: 'Escape' })
    expect(event.defaultPrevented).toBe(true)
    expect(event.cancelBubble).toBe(true)
    expect(host.querySelector('.mission-composer__picker')).toBeNull()
    expect(area.value).toBe('保留这段历史草稿')
    await openPicker(host, '主脑')
    expect(items(host).map((n) => n.textContent)).toContain(`${DEFAULT_MODEL_ID} · 已选 · 默认`)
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
  it('MissionTaskModal forwards settings to its compact composer', () => {
    const item: WorkItemDto = {
      id: 'tsk_1', session_id: 'user:primary', state: 'done', plugin: 'x', access: 'readonly', repo: null, priority: 2,
      goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
      parent_task_id: null, after_task_id: null, created_at: '', updated_at: '',
    }
    const html = renderToStaticMarkup(createElement(MissionTaskModal, {
      item, connected: true, onClose: () => undefined, onContinue: async () => receipt,
      transport: new KernelTransport('/api/v1'), tasks: [], preferences: {}, settings: view.settings,
      activeTurnId: null, activeTurnStatus: null, dispatchedTurnId: null, onConfigureModel: () => undefined,
    }))
    // SA-44 rework: the peek carries the Multica CommentInput, not the kernel model dock.
    expect(html).toContain('data-mc="comment-composer"')
    expect(html).not.toContain('任务执行模型')
  })
})
