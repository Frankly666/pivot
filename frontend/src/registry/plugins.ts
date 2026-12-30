import { createElement, lazy, useSyncExternalStore, type ComponentType, type LazyExoticComponent } from 'react'
import { Blocks, Bot, Palette, Puzzle, ShieldCheck, SlidersHorizontal, type LucideIcon } from 'lucide-react'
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
const resolvedComponents = new Map<string, ComponentType<any>>()
function once<T extends { default: ComponentType<any> }>(key: string, load: () => Promise<T>): () => Promise<T> {
  return () => {
    const existing = cache.get(key) as Promise<T> | undefined
    if (existing) return existing
    const pending = load().then((mod) => {
      if (mod?.default) resolvedComponents.set(key, mod.default)
      return mod
    }).catch((error) => {
      cache.delete(key)
      throw error
    })
    cache.set(key, pending)
    return pending
  }
}

/** Lazy view that renders synchronously via createElement with 0ms Suspense blank flash once preloaded. */
export function lazyPreloaded<T extends ComponentType<any>>(key: string, loader: () => Promise<{ default: T }>): LazyExoticComponent<T> {
  const LazyInner = lazy(loader)
  const Wrapper = (props: any) => {
    const Target = resolvedComponents.get(key) ?? LazyInner
    return createElement(Target as ComponentType<any>, props)
  }
  return Wrapper as unknown as LazyExoticComponent<T>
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
const loadWorkerTemplates = once('settings:worker-templates', () => loadSettingsBase().then(() => import('../features/settings/WorkerTemplatesPane')))
const loadExtensions = once('settings:extensions', () => loadSettingsBase().then(() => import('../plugins/library/HostExtensionsPanel')))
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
  'settings:worker-templates': loadWorkerTemplates,
  'settings:extensions': loadExtensions,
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
  { rail: { id: 'feedback', title: '反馈问题与建议', icon: Feedback, mount: lazyPreloaded('rail:feedback', loadFeedback) } },
  { screen: { id: 'console', title: '总控台', visible: () => true, mount: lazyPreloaded('screen:console', loadConsole) } },
  { screen: { id: 'daily', title: '对话', visible: () => true, mount: lazyPreloaded('screen:daily', loadDaily) } },
  { screen: { id: 'plugins', title: '插件', workspaceIcon: Extensions, visible: () => true, mount: lazyPreloaded('screen:plugins', loadPlugins) } },
  { screen: { id: 'schedules', title: '定时任务', workspaceIcon: Schedule, visible: () => true, mount: lazyPreloaded('screen:schedules', loadSchedules) } },
  { settings: { id: 'appearance', group: 'personal', title: '外观', icon: Palette, order: 20, keywords: '显示 字体 字号 西文字体 中文字体 界面文字 内容文字 跟随系统 模式 主题 深色 浅色 颜色 黑白 信息密度 减少动态效果 动画 材质 提高对比度 安装 Pivot 独立窗口 客户端 桌面 主屏幕', pane: lazy(loadAppearance) } },
  { settings: { id: 'executors', group: 'workspace', title: '执行器与模型', order: 25, icon: SlidersHorizontal, keywords: 'agent 节点 思考 思考强度 并发 超时 主脑 默认模型 模型 工作机 设备 claude code codex cursor pi hy4std hy4flash', pane: lazy(loadExecutors) } },
  { settings: { id: 'worker-templates', group: 'workspace', title: 'Worker 模板', order: 28, icon: Bot, keywords: '模板 预设 worker 角色 写代码 检查 mr review 技能 自动接力', pane: lazy(loadWorkerTemplates) } },
  { settings: { id: 'safety', group: 'personal', title: '安全与记忆', order: 30, icon: ShieldCheck, keywords: '暂停 偏好 记忆 审批 确认 权限 风险 隐私', pane: lazy(loadSafety) } },
  { settings: { id: 'capabilities', group: 'workspace', title: '工具与技能', order: 35, icon: Blocks, keywords: 'skill mcp tool 能力库 自动装配 工具 技能 插件 扩展', pane: lazy(loadCapabilities) } },
  { settings: { id: 'extensions', group: 'workspace', title: '功能扩展', order: 40, icon: Puzzle, keywords: '微内核 扩展 功能扩展 plugin.toml 热重载 运行时 开发者 诊断', pane: lazy(loadExtensions) } },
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
