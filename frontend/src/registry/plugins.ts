import { lazy, useSyncExternalStore, type ComponentType, type LazyExoticComponent } from 'react'
import { Blocks, Palette, ShieldCheck, SlidersHorizontal, type LucideIcon } from 'lucide-react'
import { Extensions, Feedback, Schedule } from '../ui/RailIcons'
import type { ScreenProps } from './types'
import type { ConsoleState } from '../lib/store'
import type { RendererProps } from './renderers'

type View<T> = LazyExoticComponent<ComponentType<T>>
export interface SettingsEntry {
  id: string
  group: 'personal' | 'workspace'
  title: string
  order: number
  icon: LucideIcon
  keywords?: string
  pane: View<ScreenProps>
}
export interface ScreenEntry {
  id: string
  title: string
  /** A first-class rail destination; pure registry metadata, never supplied by a file. */
  workspaceIcon?: LucideIcon
  mount: View<ScreenProps>
  visible: (ctx: ConsoleState) => boolean
}
export interface RailEntry {
  id: string
  title: string
  icon: LucideIcon
  touchIcon?: LucideIcon
  mount: View<{ close: (notice?: string) => void }>
}
export interface StatusBarSlotProps {
  readonly connected?: boolean
  readonly paused?: boolean
}
export interface StatusBarEntry {
  id: string
  title: string
  order: number
  mount: View<StatusBarSlotProps>
}
export interface CardActionEntry {
  id: string
  label: string
  order: number
  visible?: (task: Record<string, unknown>) => boolean
  run: (task: Record<string, unknown>) => void | Promise<void>
}
export interface ViewPlugin {
  rail?: RailEntry
  settings?: SettingsEntry
  screen?: ScreenEntry
  renderer?: { kind: string; card: View<RendererProps> }
  statusBar?: StatusBarEntry
  cardActions?: readonly CardActionEntry[]
}
export interface UIPluginBundle {
  id: string
  name: string
  views?: readonly ViewPlugin[]
  setup?: () => (() => void) | void
}

let settingsBasePromise: Promise<unknown> | undefined
const cache = new Map<string, Promise<unknown>>()
function once<T>(key: string, load: () => Promise<T>): () => Promise<T> {
  return () => {
    const existing = cache.get(key) as Promise<T> | undefined
    if (existing) return existing
    const pending = load().catch((error) => {
      cache.delete(key)
      throw error
    })
    cache.set(key, pending)
    return pending
  }
}

export const loadSettingsBase = () => (settingsBasePromise ??= import('../features/settings/settingsBaseStyles').catch((error) => {
  settingsBasePromise = undefined
  throw error
}))

const loadFeedback = once('rail:feedback', () => import('../plugins/feedback/Feedback'))
const loadConsole = once('screen:console', () => import('../features/mission/MissionControlStage'))
const loadDaily = once('screen:daily', () => import('../plugins/daily/Daily'))
const loadPlugins = once('screen:plugins', () => import('../plugins/library/PluginLibrary'))
const loadSchedules = once('screen:schedules', () => import('../features/schedules/Schedules'))
const loadAppearance = once('settings:appearance', () => import('../features/settings/SchemaSettingsPane'))
const loadExecutors = once('settings:executors', () => loadSettingsBase().then(() => import('../features/settings/ExecutorsPane')))
const loadSafety = once('settings:safety', () => import('../features/settings/SafetySettingsPane'))
const loadCapabilities = once('settings:capabilities', () => import('../plugins/capabilities/Capabilities'))
const loadReport = once('renderer:report', () => import('../features/mission/ReportArtifactCard'))
const loadPlainText = once('renderer:text', () => import('../plugins/plain-text/PlainText'))
export const loadSettingsModal = once('host:settings', () => loadSettingsBase().then(() => import('../features/settings/SettingsModal')))
export const loadWorkerSurface = loadExecutors

const PRELOADERS: Readonly<Record<string, () => Promise<unknown>>> = {
  work: loadConsole,
  chat: loadDaily,
  'screen:console': loadConsole,
  'screen:daily': loadDaily,
  'screen:plugins': loadPlugins,
  'screen:schedules': loadSchedules,
  'action:feedback': loadFeedback,
  settings: loadSettingsModal,
  'settings:appearance': loadAppearance,
  'settings:executors': loadExecutors,
  'settings:safety': loadSafety,
  'settings:capabilities': loadCapabilities,
}

export function preloadView(id: string): void {
  const loader = PRELOADERS[id]
  if (loader) void loader().catch(() => {})
}

export function preloadSettingsPane(id: string): void {
  preloadView(`settings:${id}`)
}

export function preloadCoreViews(): void {
  for (const id of ['screen:daily', 'screen:plugins', 'screen:schedules', 'settings', 'action:feedback']) {
    preloadView(id)
  }
}

const plugins: readonly ViewPlugin[] = [
  { rail: { id: 'feedback', title: '反馈问题与建议', icon: Feedback, mount: lazy(loadFeedback) } },
  { screen: { id: 'console', title: '总控台', visible: () => true, mount: lazy(loadConsole) } },
  { screen: { id: 'daily', title: '对话', visible: () => true, mount: lazy(loadDaily) } },
  { screen: { id: 'plugins', title: '插件', workspaceIcon: Extensions, visible: () => true, mount: lazy(loadPlugins) } },
  { screen: { id: 'schedules', title: '定时任务', workspaceIcon: Schedule, visible: () => true, mount: lazy(loadSchedules) } },
  { settings: { id: 'appearance', group: 'personal', title: '外观', icon: Palette, order: 20, keywords: '显示 字体 深色 浅色 颜色 黑白 信息密度 减少动态效果 提高对比度 安装 Pivot 独立窗口 客户端 桌面 主屏幕', pane: lazy(loadAppearance) } },
  { settings: { id: 'executors', group: 'workspace', title: '执行器与模型', order: 25, icon: SlidersHorizontal, keywords: 'agent 节点 思考 并发 超时 主脑 模型 工作机 claude code codex cursor pi', pane: lazy(loadExecutors) } },
  { settings: { id: 'safety', group: 'personal', title: '安全与记忆', order: 30, icon: ShieldCheck, keywords: '暂停 偏好 记忆', pane: lazy(loadSafety) } },
  { settings: { id: 'capabilities', group: 'workspace', title: '工具与技能', order: 35, icon: Blocks, keywords: 'skill mcp tool 能力库 自动装配', pane: lazy(loadCapabilities) } },
  { renderer: { kind: 'report', card: lazy(loadReport) } },
  { renderer: { kind: 'text', card: lazy(loadPlainText) } },
]

export function indexViews(entries: readonly ViewPlugin[]) {
  const rail = new Map<string, RailEntry>()
  const settings = new Map<string, SettingsEntry>()
  const screens = new Map<string, ScreenEntry>()
  const renderers = new Map<string, View<RendererProps>>()
  const statusBar = new Map<string, StatusBarEntry>()
  const cardActions = new Map<string, CardActionEntry>()
  function add<T>(map: Map<string, T>, key: string, value: T) {
    if (!key.trim() || map.has(key)) throw new Error(`视图标识为空或重复 ${key}`)
    map.set(key, value)
  }
  for (const { settings: pane, screen, renderer, rail: action, statusBar: status, cardActions: actions } of entries) {
    if (action) add(rail, action.id, action)
    if (pane) add(settings, pane.id, pane)
    if (screen) add(screens, screen.id, screen)
    if (renderer) add(renderers, renderer.kind, renderer.card)
    if (status) add(statusBar, status.id, status)
    if (actions) {
      for (const item of actions) add(cardActions, item.id, item)
    }
  }
  return {
    rail: [...rail.values()],
    settings: [...settings.values()].sort((a, b) => a.order - b.order),
    screens: [...screens.values()],
    renderers: Object.fromEntries(renderers),
    statusBar: [...statusBar.values()].sort((a, b) => a.order - b.order),
    cardActions: [...cardActions.values()].sort((a, b) => a.order - b.order),
  }
}

const dynamicPlugins: ViewPlugin[] = []
const activeBundles = new Set<string>()
const listeners = new Set<() => void>()
export let views = indexViews(plugins)

/** Reversible slot registration (Cordis-style disposer) for extensible UI plugins. */
export function registerViewPlugin(entry: ViewPlugin): () => void {
  const next = [...plugins, ...dynamicPlugins, entry]
  const indexed = indexViews(next)
  dynamicPlugins.push(entry)
  views = indexed
  for (const fn of listeners) fn()
  let active = true
  return () => {
    if (!active) return
    active = false
    const idx = dynamicPlugins.indexOf(entry)
    if (idx >= 0) dynamicPlugins.splice(idx, 1)
    views = indexViews([...plugins, ...dynamicPlugins])
    for (const fn of listeners) fn()
  }
}

/** Atomic frontend plugin bundle mount with LIFO rollback on partial failure. */
export function registerPluginBundle(bundle: UIPluginBundle): () => void {
  if (!bundle.id.trim() || activeBundles.has(bundle.id)) {
    throw new Error(`插件包标识为空或重复 ${bundle.id}`)
  }
  const disposers: Array<() => void> = []
  activeBundles.add(bundle.id)
  try {
    for (const view of bundle.views ?? []) {
      disposers.push(registerViewPlugin(view))
    }
    const teardown = bundle.setup?.()
    if (typeof teardown === 'function') disposers.push(teardown)
  } catch (error) {
    for (let i = disposers.length - 1; i >= 0; i -= 1) {
      try { disposers[i]() } catch { /* best-effort rollback */ }
    }
    activeBundles.delete(bundle.id)
    throw error
  }
  let mounted = true
  return () => {
    if (!mounted) return
    mounted = false
    for (let i = disposers.length - 1; i >= 0; i -= 1) {
      try { disposers[i]() } catch { /* best-effort teardown */ }
    }
    activeBundles.delete(bundle.id)
  }
}

export function getViews() {
  return views
}

export function subscribeViews(listener: () => void): () => void {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function useViews() {
  return useSyncExternalStore(subscribeViews, getViews, getViews)
}
