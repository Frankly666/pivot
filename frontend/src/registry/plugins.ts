import { lazy, type ComponentType, type LazyExoticComponent } from 'react'
import { Bot, Blocks, Palette, ShieldCheck, type LucideIcon } from 'lucide-react'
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
export interface ViewPlugin {
  rail?: RailEntry
  settings?: SettingsEntry
  screen?: ScreenEntry
  renderer?: { kind: string; card: View<RendererProps> }
}

let settingsBasePromise: Promise<unknown> | undefined
export const loadSettingsBase = () => (settingsBasePromise ??= import('../features/settings/settingsBaseStyles').catch((error) => {
  settingsBasePromise = undefined
  throw error
}))

const plugins: readonly ViewPlugin[] = [
  { rail: { id: 'feedback', title: '反馈问题与建议', icon: Feedback, mount: lazy(() => import('../plugins/feedback/Feedback')) } },
  { screen: { id: 'console', title: '总控台', visible: () => true, mount: lazy(() => import('../features/mission/MissionControlStage')) } },
  { screen: { id: 'daily', title: '对话', visible: () => true, mount: lazy(() => import('../plugins/daily/Daily')) } },
  { screen: { id: 'plugins', title: '插件', workspaceIcon: Extensions, visible: () => true, mount: lazy(() => import('../plugins/library/PluginLibrary')) } },
  { screen: { id: 'schedules', title: '定时任务', workspaceIcon: Schedule, visible: () => true, mount: lazy(() => import('../features/schedules/Schedules')) } },
  { settings: { id: 'appearance', group: 'personal', title: '外观', icon: Palette, order: 20, keywords: '显示 字体 深色 浅色 主题 颜色 界面材质 轻透 精密 柔瓷 信息密度 减少动态效果 提高对比度 安装 Pivot 独立窗口 客户端 桌面 主屏幕', pane: lazy(() => import('../features/settings/SchemaSettingsPane')) } },
  { settings: { id: 'executors', group: 'workspace', title: '执行器与模型', order: 25, icon: Bot, keywords: 'agent 节点 思考 并发 超时 主脑 模型 工作机 claude code codex cursor pi', pane: lazy(() => loadSettingsBase().then(() => import('../features/settings/ExecutorsPane'))) } },
  { settings: { id: 'safety', group: 'personal', title: '安全与记忆', order: 30, icon: ShieldCheck, keywords: '暂停 偏好 记忆', pane: lazy(() => import('../features/settings/SafetySettingsPane')) } },
  { settings: { id: 'capabilities', group: 'workspace', title: '工具与技能', order: 35, icon: Blocks, keywords: 'skill mcp tool 能力库 自动装配', pane: lazy(() => import('../plugins/capabilities/Capabilities')) } },
  { renderer: { kind: 'report', card: lazy(() => import('../features/mission/ReportArtifactCard')) } },
  { renderer: { kind: 'text', card: lazy(() => import('../plugins/plain-text/PlainText')) } },
]

export function indexViews(entries: readonly ViewPlugin[]) {
  const rail = new Map<string, RailEntry>()
  const settings = new Map<string, SettingsEntry>()
  const screens = new Map<string, ScreenEntry>()
  const renderers = new Map<string, View<RendererProps>>()
  function add<T>(map: Map<string, T>, key: string, value: T) {
    if (!key.trim() || map.has(key)) throw new Error(`视图标识为空或重复 ${key}`)
    map.set(key, value)
  }
  for (const { settings: pane, screen, renderer, rail: action } of entries) {
    if (action) add(rail, action.id, action)
    if (pane) add(settings, pane.id, pane)
    if (screen) add(screens, screen.id, screen)
    if (renderer) add(renderers, renderer.kind, renderer.card)
  }
  return { rail: [...rail.values()], settings: [...settings.values()].sort((a, b) => a.order - b.order), screens: [...screens.values()], renderers: Object.fromEntries(renderers) }
}
export const views = indexViews(plugins)
