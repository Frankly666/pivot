/** Shared props interface for registry-driven screens & settings panels (02 §3.8). */

import type { DecisionChoice } from '../contracts/api'
import type { ConsoleState } from '../lib/store'
import type { ThemeMode } from '../lib/prefs'

export interface ConsoleDispatch {
  readonly sendMessage: (text: string, refId?: string) => Promise<void>
  readonly resolveGate: (gateId: string, decision: DecisionChoice, text?: string) => Promise<void>
  readonly cancelItem: (id: string) => Promise<void>
  readonly setPaused: (paused: boolean) => Promise<void>
  readonly saveUiSetting: (key: string, value: unknown) => Promise<void>
  readonly savePreference: (key: string, value: string | null) => Promise<void>
  readonly toggleWorker: (id: string, paused: boolean) => Promise<void>
  readonly setTheme: (mode: ThemeMode) => void
  readonly retryConnect: () => void
}

export interface ScreenProps {
  readonly view: ConsoleState
  readonly dispatch: ConsoleDispatch
  readonly theme: ThemeMode
}
