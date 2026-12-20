import { SCREENS } from '../../registry/screens'
import type { ScreenEntry } from '../../registry/screens'
import type { MainView } from './MainSurface'

export interface ShellViewMeta {
  readonly label: string
  readonly description: string
  readonly kind: 'workspace' | 'conversation' | 'settings' | 'integration' | 'screen'
}

const VIEW_META: Record<Exclude<MainView, `screen:${string}`>, ShellViewMeta> = {
  board: { label: '工作区', description: '查看任务、流程和执行结果。', kind: 'workspace' },
  daily: { label: '对话', description: '与 Super Agent 连续协作。', kind: 'conversation' },
  settings: { label: '设置', description: '配置外观、执行器、模型和工作区能力。', kind: 'settings' },
  worker: { label: 'Worker', description: '查看执行节点和运行状态。', kind: 'settings' },
  magpie: { label: 'Magpie 工作台', description: '打开受信的官方工作台。', kind: 'integration' },
}

const SCREEN_DESCRIPTIONS: Readonly<Record<string, string>> = {
  plugins: '管理任务插件、工作流、技能和工具。',
  schedules: '查看和管理已安排的任务。',
}

/** Screen labels come from the view registry, never a duplicated label table. */
export function getShellViewMeta(view: MainView, screens: readonly ScreenEntry[] = SCREENS): ShellViewMeta {
  if (view.startsWith('screen:')) {
    const id = view.slice('screen:'.length)
    const title = screens.find((entry) => entry.id === id)?.title?.trim()
    const label = title || id || '工作区页面'
    return { label, description: SCREEN_DESCRIPTIONS[id] ?? `${label}工作区页面。`, kind: 'screen' }
  }
  return VIEW_META[view as Exclude<MainView, `screen:${string}`>]
}

export function getConnectionState(connected: boolean, loading: boolean, resyncing: boolean) {
  if (loading) return 'loading' as const
  if (!connected) return 'offline' as const
  if (resyncing) return 'resyncing' as const
  return 'ready' as const
}

export function getConnectionLabel(state: ReturnType<typeof getConnectionState>) {
  return state === 'loading' ? '正在连接控制面'
    : state === 'offline' ? '控制面连接已断开'
      : state === 'resyncing' ? '正在同步最新状态' : '控制面已连接'
}

/** Keyboard hint for the global task search command palette. */
export function searchShortcutLabel(platform?: string): string {
  const value = platform ?? (typeof navigator === 'undefined'
    ? ''
    : `${navigator.platform ?? ''} ${navigator.userAgent ?? ''}`)
  return /mac|iphone|ipad|ipod/i.test(value) ? '⌘K' : 'Ctrl K'
}
