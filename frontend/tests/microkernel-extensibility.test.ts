import { createElement, lazy } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { Bot } from 'lucide-react'
import { getViews, registerPluginBundle, registerViewPlugin, subscribeViews } from '../src/registry/plugins'
import { getExtensionErrors, loadExtensionModules, setExtensionEnabled, syncExtensionStates } from '../src/registry/extensions'
import { resolveArtifactRenderer } from '../src/registry/renderers'
import { DesktopStatusBar } from '../src/features/shell/DesktopStatusBar'
import { MissionCard } from '../src/features/mission/MissionCard'
import { parseExecutorStatus } from '../src/features/settings/CloudSetup'
import { ExtensionConfigForm } from '../src/plugins/library/HostExtensionsPanel'

describe('microkernel frontend extensibility seams', () => {
  it('supports reversible ViewPlugin registration and disposal across all slots', () => {
    const baseScreens = getViews().screens.length
    const baseSettings = getViews().settings.length
    let notifications = 0
    const unsub = subscribeViews(() => { notifications += 1 })
    const Dummy = lazy(async () => ({ default: () => null }))

    const dispose = registerViewPlugin({
      screen: { id: 'ext-custom', title: '自定义扩展页', visible: () => true, mount: Dummy },
      settings: { id: 'ext-settings', group: 'workspace', title: '扩展设置', order: 99, icon: Bot, keywords: 'ext', pane: Dummy },
      renderer: { kind: 'custom-card', card: Dummy },
    })

    expect(notifications).toBe(1)
    expect(getViews().screens.length).toBe(baseScreens + 1)
    expect(getViews().settings.length).toBe(baseSettings + 1)
    expect(getViews().renderers['custom-card']).toBeDefined()

    // Duplicate registration must fail loud.
    expect(() => registerViewPlugin({
      screen: { id: 'ext-custom', title: '重复', visible: () => true, mount: Dummy },
    })).toThrow(/重复/)

    dispose()
    expect(notifications).toBe(2)
    expect(getViews().screens.length).toBe(baseScreens)
    expect(getViews().settings.length).toBe(baseSettings)
    expect(getViews().renderers['custom-card']).toBeUndefined()
    unsub()
  })

  it('accepts a 5th executor in schema_version=2 payloads while preserving strict v1 validation', () => {
    const base = {
      checked_at: '2026-12-23T08:00:00Z',
      valid_until: '2026-12-23T08:01:30Z',
      state: 'online',
      last_report_at: '2026-12-23T07:59:55Z',
      nodes: { total: 1, online: 1, pending_report: 0, stale: 0, paused: 0, revoked: 0, unclassified: 0 },
      executors: [
        { id: 'claude-code', state: 'online', reason: null, online_nodes: 1, last_report_at: '2026-12-23T07:59:55Z' },
        { id: 'codex', state: 'partial', reason: 'missing_adapter', online_nodes: 0, last_report_at: '2026-12-23T07:59:55Z' },
        { id: 'pi', state: 'partial', reason: 'missing_adapter', online_nodes: 0, last_report_at: '2026-12-23T07:59:55Z' },
        { id: 'cursor', state: 'partial', reason: 'missing_adapter', online_nodes: 0, last_report_at: '2026-12-23T07:59:55Z' },
      ],
    }
    const fifth = { id: 'dsh-headless', state: 'online', reason: null, online_nodes: 1, last_report_at: '2026-12-23T07:59:55Z' }

    // v1 payload remains strict (rejects unexpected 5th class).
    expect(parseExecutorStatus({ ...base, executors: [...base.executors, fifth] })).toBeUndefined()

    // v2 extensible payload accepts 5th class cleanly.
    const parsed = parseExecutorStatus({ ...base, schema_version: 2, executors: [...base.executors, fifth] })
    expect(parsed?.executors.map(e => e.id)).toContain('dsh-headless')

    // v2 still rejects duplicate IDs and contradictory node sums.
    expect(parseExecutorStatus({ ...base, schema_version: 2, executors: [...base.executors, fifth, fifth] })).toBeUndefined()
    expect(parseExecutorStatus({ ...base, schema_version: 2, nodes: { ...base.nodes, total: 99 } })).toBeUndefined()
  })

  it('mounts and rolls back UIPluginBundle atomically across statusBar, cardActions, and live artifact renderers', () => {
    const Dummy = lazy(async () => ({ default: () => null }))
    const CustomArtifact = lazy(async () => ({ default: () => null }))
    const events: string[] = []

    // Atomic bundle mount with ordered statusBar, cardActions, and live artifact renderer.
    const unmount = registerPluginBundle({
      id: 'ext.bundle.telemetry',
      name: 'Telemetry Bundle',
      views: [
        {
          renderer: { kind: 'mermaid-live', card: CustomArtifact },
          statusBar: { id: 'quota-pill', title: 'Quota', order: 20, mount: Dummy },
          cardActions: [
            { id: 'act-b', label: 'Action B', order: 20, run: () => {} },
            { id: 'act-a', label: 'Action A', order: 10, run: () => {} },
          ],
        },
      ],
      setup: () => {
        events.push('setup')
        return () => events.push('teardown')
      },
    })

    expect(events).toEqual(['setup'])
    expect(resolveArtifactRenderer('mermaid-live')).toBe(CustomArtifact)
    expect(getViews().statusBar.map(s => s.id)).toEqual(['quota-pill'])
    expect(getViews().cardActions.map(a => a.id)).toEqual(['act-a', 'act-b'])

    // Partial failure inside setup rolls back previously registered views atomically.
    expect(() => registerPluginBundle({
      id: 'ext.bundle.broken',
      name: 'Broken Bundle',
      views: [{ statusBar: { id: 'temp-pill', title: 'Temp', order: 1, mount: Dummy } }],
      setup: () => { throw new Error('boom') },
    })).toThrow('boom')
    expect(getViews().statusBar.map(s => s.id)).toEqual(['quota-pill'])

    unmount()
    expect(events).toEqual(['setup', 'teardown'])
    expect(getViews().statusBar).toEqual([])
    expect(getViews().cardActions).toEqual([])
    expect(resolveArtifactRenderer('mermaid-live')).not.toBe(CustomArtifact)
  })

  it('auto-loads drop-in extension modules with fault isolation and renders statusBar slots live', () => {
    const Dummy = lazy(async () => ({ default: () => null }))
    const beforeErrs = getExtensionErrors().length
    const unmount = loadExtensionModules({
      '../../../extensions/good/frontend.ts': {
        default: {
          id: 'ext.good',
          name: 'Good Extension',
          views: [{ statusBar: { id: 'good-pill', title: 'Good Pill', order: 1, mount: Dummy } }],
        },
      },
      '../../../extensions/bad/frontend.ts': {
        default: { notABundle: true },
      },
    })

    expect(getExtensionErrors().length).toBe(beforeErrs + 1)
    const html = renderToStaticMarkup(createElement(DesktopStatusBar, {
      view: { connected: true, initialSnapshot: undefined, activityResyncing: false, paused: false },
      onlineWorkers: 1,
      workerTotal: 1,
      model: 'test/model',
    }))
    expect(html).toContain('data-status-slot="good-pill"')

    // Live hot-unplug removes the UI slot immediately; hot-replug restores it without reload.
    expect(setExtensionEnabled('good', false)).toBe(true)
    expect(getViews().statusBar).toEqual([])
    syncExtensionStates([{ id: 'good', enabled: true }])
    expect(getViews().statusBar.map(s => s.id)).toEqual(['good-pill'])

    unmount()
    expect(getViews().statusBar).toEqual([])
  })

  it('renders dynamically registered cardActions live on MissionCard and honors visibility predicates', () => {
    const unmount = registerPluginBundle({
      id: 'ext.card.actions',
      name: 'Card Actions Ext',
      views: [{
        cardActions: [
          {
            id: 'export-done',
            label: '导出报告',
            order: 10,
            visible: task => task.state === 'done',
            run: () => {},
          },
          {
            id: 'only-failed',
            label: '失败诊断',
            order: 20,
            visible: task => task.state === 'failed',
            run: () => {},
          },
        ],
      }],
    })

    const doneCard = renderToStaticMarkup(createElement(MissionCard, {
      item: {
        id: 'tsk_ext_1', session_id: 'user:primary', state: 'done', plugin: 'research',
        access: 'readonly', repo: null, priority: 2, goal: '测试任务',
        latest_result: '完成', blocker: null, next_action: null, artifacts: [],
        iteration: 1, parent_task_id: null, after_task_id: null,
        created_at: '2026-12-23T08:00:00Z', updated_at: '2026-12-23T08:00:00Z',
      },
      gates: [],
      onOpenDetail: () => {},
    }))
    expect(doneCard).toContain('data-card-ext-action="export-done"')
    expect(doneCard).toContain('导出报告')
    expect(doneCard).not.toContain('data-card-ext-action="only-failed"')

    unmount()
    expect(getViews().cardActions).toEqual([])
  })

  it('auto-renders typed declarative [config.*] form inputs for drop-in extensions', () => {
    const html = renderToStaticMarkup(createElement(ExtensionConfigForm, {
      ext: {
        id: 'runtime-pulse',
        name: '运行脉搏',
        version: '1.0.0',
        description: '示例扩展',
        enabled: true,
        has_backend: true,
        has_frontend: true,
        config_schema: [
          { key: 'track_turns', type: 'bool', label: '统计回合提交次数', default: true, description: '' },
          { key: 'label', type: 'string', label: '状态栏文案', default: '脉搏正常', description: '' },
          { key: 'interval_s', type: 'int', label: '采样间隔', default: 5, description: '' },
        ],
        config: { track_turns: true, label: '运行中', interval_s: 10 },
      },
      busy: false,
      onSave: async () => {},
    }))
    expect(html).toContain('data-ext-config-form="runtime-pulse"')
    expect(html).toContain('type="checkbox"')
    expect(html).toContain('type="text"')
    expect(html).toContain('type="number"')
    expect(html).toContain('value="运行中"')
    expect(html).toContain('保存配置')
  })
})
