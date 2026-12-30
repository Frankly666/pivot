/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-registry__types.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:267 (data-act="toggle-theme")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Shared props interface for registry-driven screens & settings panels (02 §3.8). */

import type { DailyMode } from '../contracts/daily'
import type { TaskDetailDto, CardActionRequest, DecisionChoice, MessageReceiptDto, MessageSubmissionDto, PluginCatalogDto, TaskPriority, WorkItemDto } from '../contracts/api'
import type { MissionFilter } from '../lib/missionCounts'
import type { ConsoleState } from '../lib/store'
import type { ThemeMode } from '../lib/prefs'
import type { WorkLookupActivityView } from '../lib/turnLookupActivity'
import type { TurnStatusView } from '../lib/turnStatus'
import type { KernelTransport } from '../lib/transport'

export interface ConsoleDispatch {
  readonly runResultAction?: (parent: WorkItemDto, detail: TaskDetailDto, id: string, commandId: string) => Promise<WorkItemDto>
  readonly sendMessage: (submission: MessageSubmissionDto) => Promise<MessageReceiptDto>
  readonly stopTurn: (turnId: string) => Promise<{ turn_id: string; status: MessageReceiptDto['status']; aborted: boolean }>
  readonly resolveGate: (gateId: string, decision: DecisionChoice, text?: string) => Promise<void>
  readonly cancelItem: (id: string) => Promise<void>
  readonly setTaskPriority?: (item: WorkItemDto, value: TaskPriority, commandId: string) => Promise<void>
  readonly setPaused: (paused: boolean) => Promise<void>
  readonly refreshModels: () => Promise<void>
  readonly saveModel: (model: string) => Promise<void>
  readonly saveUiSetting: (key: string, value: unknown) => Promise<void>
  readonly savePreference: (key: string, value: string | null) => Promise<void>
  /** An executor recheck has already read a current worker snapshot. */
  readonly observeWorkers?: (workers: ConsoleState['workers']) => void
  readonly toggleWorker: (id: string, paused: boolean) => Promise<void>
  readonly setTheme: (mode: ThemeMode) => void
  readonly retryConnect: () => void
}

export interface MissionViewControls {
  readonly workLookupActivity?: WorkLookupActivityView
  readonly turnStatus?: TurnStatusView
  readonly pluginShortcut?: { label: string; plugin: string; open: () => void }
  readonly registeredDetail?: string
  readonly chatOpen?: boolean
  readonly setChatOpen?: (open: boolean) => void
  readonly boardRequest?: number
  /** Search-only: the three columns are the status surface; filter pills are gone. */
  readonly searchQuery: string
  readonly seedText: string
  readonly seedRevision: number
  readonly onSearchChange: (query: string) => void
  readonly notesOpen: boolean
  readonly notesText: string
  readonly onToggleNotes: () => void
  readonly onNotesTextChange: (text: string) => void
  readonly onSendNotesToComposer: (text: string) => void
  readonly onOpenWorkbench: () => void
  /** Open settings shell; pass a pane id to jump, or omit to reopen the last/default pane. */
  readonly onOpenSettingsPane: (pane?: string) => void
  /** Jump straight to the Daily tab in Codex work/config mode with an optional starter prompt. */
  readonly onOpenDailyConfig?: (seed?: string, mode?: DailyMode) => void
  readonly dailyConfigRequest?: { readonly threadId: string; readonly seed: string; readonly mode?: DailyMode; readonly revision: number }
  /** SA-42 D: the rail SearchButton opens the Multica-style command palette. */
  readonly onOpenSearch: () => void
  readonly onCloseSearch: () => void
  readonly searchOpen: boolean
}

/** SA-41: kernel state re-attached to the Multica page header / rail (AppShell → screen).
 * Optional so existing screens/tests keep compiling. */
export interface ShellChrome {
  readonly counts: Readonly<Record<MissionFilter, number>>
  readonly connected: boolean
  readonly paused: boolean
  readonly onlineWorkers: number
  readonly workerTotal: number
  readonly workerHeartbeat?: number
  readonly plugins: readonly PluginCatalogDto[]
  readonly theme: ThemeMode
  readonly onTogglePause: () => void
  readonly onOpenWorkbench: () => void
  readonly onOpenAppearance: () => void
  readonly onOpenSettings: () => void
  readonly onOpenSettingsPane: (pane?: string) => void
  readonly onFocusDispatch: () => void
  /** SA-42 D: opens the Multica-style command palette (rail search / ⌘K). */
  readonly onOpenSearch: () => void
  readonly onBrandClick: () => void
}

export interface ScreenProps {
  readonly transport?: KernelTransport
  readonly registeredDetail?: string
  readonly view: ConsoleState
  readonly dispatch: ConsoleDispatch
  readonly theme: ThemeMode
  readonly openWorkbench?: () => void
  /** Executes a generic card action; optional so existing screens/tests keep compiling. */
  readonly runCardAction?: (request: CardActionRequest) => Promise<void>
  /** Content toolbar / composer controls; optional so existing screens/tests keep compiling. */
  readonly mission?: MissionViewControls
  /** SA-41 Multica shell chrome kernel fields; optional for legacy callers/tests. */
  readonly shellChrome?: ShellChrome
}
