import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { INITIAL_STATE, reduceConsoleState } from '../src/lib/store'
import { receiptFromMessage, submitWithReconciliation } from '../src/lib/submissions'
import { reconnectDelay } from '../src/lib/reconnect'
import { TransportError } from '../src/lib/transport'
import type { MessageDto } from '../src/contracts/api'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import GenericArtifactCard from '../src/features/mission/GenericArtifactCard'
import { MissionTaskModal } from '../src/features/mission/MissionTaskModal'
import ModelSettingsDrawer from '../src/features/workbench/ModelSettingsDrawer'
import WorkbenchModal from '../src/features/workbench/WorkbenchModal'
import SchemaSettingsPane from '../src/features/settings/SchemaSettingsPane'
import { AppShell } from '../src/features/shell/AppShell'
import { KernelTransport } from '../src/lib/transport'
import { resolveArtifactRenderer } from '../src/registry/renderers'
import { SCREENS } from '../src/registry/screens'
import { SETTINGS_PANES } from '../src/registry/settings'
import type { ConsoleDispatch } from '../src/registry/types'

const noopDispatch: ConsoleDispatch = {
  sendMessage: async () => ({ message_id: 'msg_test', session_id: 'user:primary', client_message_id: 'cm_test', turn_id: 'trn_test', status: 'pending', duplicate: false }),
  stopTurn: async () => ({ turn_id: 'trn_test', status: 'aborted', aborted: true }),
  resolveGate: async () => undefined,
  cancelItem: async () => undefined,
  setPaused: async () => undefined,
  refreshModels: async () => undefined,
  saveModel: async () => undefined,
  saveUiSetting: async () => undefined,
  savePreference: async () => undefined,
  toggleWorker: async () => undefined,
  setTheme: () => undefined,
  retryConnect: () => undefined,
}

describe('Pivot2 console store & registries', () => {
  it('stays disconnected offline without fake data and reduces all 6 SSE event kinds', () => {
    expect(INITIAL_STATE.initialSnapshot).toBe('loading')
    const offline = reduceConsoleState(INITIAL_STATE, { type: 'disconnect', error: '控制面未连接' })
    expect(offline.initialSnapshot).toBe('failed')
    expect(offline.connected).toBe(false)
    expect(offline.items).toHaveLength(0)

    let state = reduceConsoleState(offline, {
      type: 'snapshot',
      snapshot: {
        paused: false,
        messages: [],
        items: [],
        gates: [],
        preferences: {},
        workers: [],
        plugins: [],
      },
    })
    expect(state.connected).toBe(true)
    expect(state.initialSnapshot).toBeUndefined()
    expect(reduceConsoleState(state, { type: 'disconnect' }).initialSnapshot).toBeUndefined()

    state = reduceConsoleState(state, {
      type: 'sse',
      kind: 'task',
      payload: {
        task: {
          id: 'tsk_1',
          session_id: 'user:primary',
          state: 'waiting',
          plugin: 'code-change',
          access: 'worktree',
          repo: null,
          priority: 1,
          goal: '修复空指针',
          latest_result: '待你验收',
          blocker: null,
          next_action: '采纳或返工',
          artifacts: [],
          iteration: 1,
          parent_task_id: null,
          after_task_id: null,
          created_at: '2026-12-03T00:00:00Z',
          updated_at: '2026-12-03T00:00:00Z',
        },
      },
    })
    state = reduceConsoleState(state, { type: 'sse', kind: 'runtime', payload: { paused: true } })
    expect(state.paused).toBe(true)
    state = reduceConsoleState({ ...state, activeTurnId: 'trn_new', activeTurnStatus: 'processing' }, { type: 'sse', kind: 'turn', payload: { phase: 'end', turn_id: 'trn_old', task_ids: ['tsk_1'] } })
    expect(state.activeTurnId).toBe('trn_new')
    state = reduceConsoleState(state, { type: 'sse', kind: 'turn', payload: { phase: 'end', turn_id: 'trn_new', task_ids: ['tsk_1'] } })
    expect(state.activeTurnId).toBeNull()
    expect(state.dispatchedTurnId).toBe('trn_new')
    state = reduceConsoleState({ ...state, activeTurnId: 'trn_stop', activeTurnStatus: 'processing', dispatchedTurnId: null }, { type: 'sse', kind: 'turn', payload: { phase: 'end', turn_id: 'trn_stop', status: 'aborted', task_ids: [] } })
    expect(state.activeTurnId).toBeNull()
    expect(state.dispatchedTurnId).toBeNull()
    const proj = buildMissionProjection(state.items, 'all', '')
    expect(proj.counts.attention).toBe(1)
  })

  it('reconciles only uncertain submissions and preserves server terminal truth', async () => {
    const submission = { client_message_id: 'cm_retry', text: '原始提交', task_ref: null, attachments: [] }
    let sends = 0
    await expect(submitWithReconciliation({
      sendMessage: async () => { sends += 1; throw new TransportError('同 ID 不同内容', 409) },
      fetchSnapshot: async () => { throw new Error('must not reconcile 4xx') },
    }, submission)).rejects.toThrow('同 ID 不同内容')
    expect(sends).toBe(1)
    const message: MessageDto = { id: 'msg_reconciled', session_id: 'user:primary', client_message_id: 'cm_retry', role: 'user', text: '原始提交', blocks: [], channel: 'web', created_at: '2026-12-03T00:00:00Z', status: 'failed', turn_id: 'trn_reconciled' }
    expect(receiptFromMessage(message)).toMatchObject({ message_id: 'msg_reconciled', turn_id: 'trn_reconciled', status: 'failed', duplicate: true })
    expect(receiptFromMessage({ ...message, status: 'pending' })).toBeNull()
    expect(receiptFromMessage({ ...message, status: 'processing' })).toBeNull()
    const accepted = await submitWithReconciliation({
      sendMessage: async () => { sends += 1; if (sends === 2) throw new TypeError('response lost'); return { message_id: 'msg_reconciled', session_id: 'user:primary', client_message_id: 'cm_retry', turn_id: 'trn_reconciled', status: 'failed', duplicate: true } },
      fetchSnapshot: async () => ({ messages: [message] }),
    }, submission)
    expect(accepted.status).toBe('failed')
    expect(sends).toBe(2)
  })

  it('uses the legacy task-detail hierarchy without the generic full-width action modal', () => {
    const html = renderToStaticMarkup(createElement(MissionTaskModal, {
      item: {
        id: 'tsk_detail', session_id: 'user:primary', state: 'done', plugin: 'research', access: 'readonly',
        repo: null, priority: 2, goal: '暂停期间派单测试', latest_result: '完成', blocker: null,
        next_action: '查看结论', artifacts: [], iteration: 1, parent_task_id: null, after_task_id: null,
        created_at: '2026-12-03T00:00:00Z', updated_at: '2026-12-03T00:00:00Z',
      },
      connected: true,
      onClose: () => undefined,
      onContinue: noopDispatch.sendMessage,
      transport: new KernelTransport('/api/v1'),
      tasks: [], preferences: {}, activeTurnId: null, activeTurnStatus: null, dispatchedTurnId: null,
      onConfigureModel: () => undefined,
    }))
    expect(html).toContain('mission-modal-dialog')
    expect(html).toContain('mission-modal-bar')
    expect(html).toContain('focus-prompt-card')
    expect(html).toContain('data-mc="comment-composer"')
    expect(html).not.toContain('>基于此项继续</button>')
    expect(html).not.toContain('class="pivot-modal"')
  })

  it('has console and daily screen registry, unknown artifact fallback, and dynamic ui_schema rendering', () => {
    // 内置顺序、唯一性与默认项固定，扩展项可按 order 插入。
    const builtinScreens = ['console', 'daily']
    const builtinSettings = ['appearance', 'executors', 'safety', 'capabilities']
    expect(SCREENS.map((s) => s.id).filter(id => builtinScreens.includes(id))).toEqual(builtinScreens)
    expect(SCREENS[0]?.id).toBe('console')
    expect(new Set(SCREENS.map((s) => s.id)).size).toBe(SCREENS.length)
    expect(SCREENS.every((s) => Boolean(s.mount) && typeof s.visible === 'function')).toBe(true)
    expect(SETTINGS_PANES.map((pane) => pane.id).filter(id => builtinSettings.includes(id))).toEqual(builtinSettings)
    expect(SETTINGS_PANES[0]?.id).toBe('appearance')
    expect(new Set(SETTINGS_PANES.map((pane) => pane.id)).size).toBe(SETTINGS_PANES.length)
    expect(SETTINGS_PANES.map((pane) => pane.order)).toEqual([...SETTINGS_PANES].map((pane) => pane.order).sort((a, b) => a - b))
    expect(SETTINGS_PANES.every((pane) => Boolean(pane.pane))).toBe(true)
    expect(resolveArtifactRenderer('unknown_future_kind')).toBeDefined()

    const artHtml = renderToStaticMarkup(
      createElement(GenericArtifactCard, {
        artifact: { kind: 'unknown_kind', uri: '/api/v1/user/artifacts/abc', sha256: 'abc', title: '未知产物', size: 42 },
      }),
    )
    expect(artHtml).toContain('未知产物')

    const settingsHtml = renderToStaticMarkup(
      createElement(SchemaSettingsPane, {
        view: {
          ...INITIAL_STATE,
          connected: true,
          settings: {
            paused: false,
            model: 'cursor/grok-4.7@500k',
            model_catalog: { state: 'unverified', models: [], checked_at: null, message: '尚未刷新' },
            model_console: { state: 'blocked', embed_url: null, open_url: null, message: '不可嵌入' },
            ui_schema: [{ key: 'custom_limit', schema: { title: '并发上限', description: '5', type: 'number' } }],
            channels: [],
          },
        },
        dispatch: noopDispatch,
        theme: 'light-frost',
      }),
    )
    expect(settingsHtml).toContain('并发上限')
    // SA-45 rework: Multica AppearanceTab IA (mode segment + ThemeSwatch), not six-card grid
    expect(settingsHtml).toContain('mc-segmented')
    expect(settingsHtml).toContain('跟随系统')
    expect(settingsHtml).toContain('data-theme-swatch')
    expect(settingsHtml).toContain('霜玻璃')
    expect(settingsHtml).toContain('导入主题')
    expect(settingsHtml).not.toContain('appearance-card__name')

    const shellHtml = renderToStaticMarkup(createElement(AppShell))
    expect(shellHtml).toContain('页面加载中…')
    expect(shellHtml).toContain('aria-label="对话"')
    expect(shellHtml).not.toContain('把注意力，留给重要的决定')
    expect(shellHtml).toContain('class="topbar__nav"')
    expect(shellHtml).not.toContain('class="topbar__filters"')
    expect(shellHtml).not.toContain('class="topbar__search"')
    expect(shellHtml).not.toContain('role="tablist"')
    const settingsState = { ...INITIAL_STATE, settings: { paused: false, model: null, model_catalog: { state: 'unverified' as const, models: [], checked_at: null, message: '尚未刷新' }, model_console: { state: 'unconfigured' as const, embed_url: null, open_url: null, message: '' }, ui_schema: [], channels: [] } }
    const viewProps = { view: settingsState, dispatch: noopDispatch, theme: 'light-frost' as const }
    const verify = async () => ({ state: 'blocked' as const, embed_url: null, open_url: null, message: 'blocked' })
    // ONE top-level dialog: one title, one close, one backdrop, one aria-modal.
    const collapsed = renderToStaticMarkup(createElement(WorkbenchModal, { ...viewProps, onVerify: verify, onClose: () => undefined, onOpenModelSettings: () => undefined }))
    expect(collapsed).toContain('关闭 Magpie 工作台')
    expect(collapsed).toContain('其他 Agent')
    expect(collapsed.match(/role="dialog"/g)).toHaveLength(1)
    expect(collapsed.match(/aria-modal="true"/g)).toHaveLength(1)
    expect(collapsed.match(/class="workbench-backdrop"/g)).toHaveLength(1)
    expect(collapsed.match(/class="workbench-dialog__close"/g)).toHaveLength(1)
    expect(collapsed).toContain('Magpie 工作台</h2>')
    expect(collapsed).not.toContain('Pivot2 · 模型与用量')
    // Native iframe is ALWAYS mounted (unchanged src).
    expect(collapsed).toContain('workbench-dialog__frame')
    // The shortcut shows status without offering a second model picker or write path.
    expect(collapsed).toContain('Pivot2 主脑模型')
    expect(collapsed).toContain('前往设置')
    expect(collapsed).not.toContain('<select')
    expect(collapsed).not.toContain('保存选模')
    const picker = renderToStaticMarkup(createElement(ModelSettingsDrawer, {
      view: { ...settingsState, settings: { ...settingsState.settings, model: 'vendor/known' } },
      onOpenModelSettings: () => undefined,
    }))
    expect(picker).toContain('vendor/known')
    expect(picker).toContain('目录未验证')
    expect(picker).toContain('前往设置')
    expect(picker).not.toContain('aria-modal')
    expect(picker).not.toContain('关闭')
  })

  it('rebases kernel-root-relative hrefs onto the transport base and passes absolute urls through', () => {
    const transport = new KernelTransport('/pivot2/api/v1')
    expect(transport.resolveHref('/api/v1/user/artifacts/abc')).toBe('/pivot2/api/v1/user/artifacts/abc')
    expect(transport.resolveHref('/user/artifacts/abc')).toBe('/pivot2/api/v1/user/artifacts/abc')
    expect(transport.resolveHref('https://example.invalid/x')).toBe('https://example.invalid/x')
    expect(transport.resolveHref('//example.invalid/x')).toBe('//example.invalid/x')
    expect(new KernelTransport('/api/v1').resolveHref('/api/v1/user/artifacts/abc')).toBe('/api/v1/user/artifacts/abc')
  })

  it('caps reconnect backoff at 30s and starts at 1s', () => {
    expect(reconnectDelay(0, () => 0.5)).toBe(1000)
    expect(reconnectDelay(3, () => 0.5)).toBe(8000)
    expect(reconnectDelay(40, () => 0.5)).toBe(30000)
    expect(reconnectDelay(40, () => 1)).toBe(30000)
    expect(reconnectDelay(2, () => 0)).toBe(3000)
  })
})
