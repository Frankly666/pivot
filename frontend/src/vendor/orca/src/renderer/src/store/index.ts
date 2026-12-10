/* Pivot2 vendor bridge for Orca's renderer store entry point.
 * Orca: src/renderer/src/store/index.ts
 * The Electron app store (all slices, IPC-backed settings, host catalog) is not wired here.
 * This zustand store holds only the default-valued local settings the vendored agents pane
 * displays; read/write through Electron IPC is a documented gap in RESULT.md. No saved agent
 * configuration is invented. */
import { create } from 'zustand'
import type { AppState } from './types'
import { buildDefaultSettings } from '../../../shared/settings/default-global-settings'

const platform = typeof navigator !== 'undefined' && /Win/i.test(navigator.platform) ? 'win32' : 'linux'

const initialSettings = buildDefaultSettings({
  workspaceDir: '',
  appFontFamily: '',
  editorAutoSaveDelayMs: 1000,
  primarySelectionMiddleClickPaste: false,
  primarySelectionDefaultedForLinux: true,
  terminalFontFamily: '',
  terminalFontWeight: 400,
  terminalInactivePaneOpacity: 1,
  terminalRightClickToPaste: false,
  notifications: {} as never,
  voice: {} as never,
})

export const useAppStore = create<AppState>()(() => ({
  settings: initialSettings,
  settingsSearchQuery: '',
  runtimeEnvironments: [],
  runtimeEnvironmentCatalogHydrated: false,
  checkAgentCliUpdates: () => Promise.resolve(),
  clearAgentCliUpdates: () => {},
  refreshDetectedAgents: () => Promise.resolve([]),
  fetchSettings: () => Promise.resolve(),
  updateSettingsOrThrow: () => Promise.resolve(),
  localWindowsRuntimeCapabilities: { wslAvailable: false, wslDistros: [], isLoading: false },
  platform,
}) as unknown as AppState)

/** Browser stand-in for the Orca preload API used by vendored code at call time, not at import. */
if (typeof window !== 'undefined' && !('api' in window)) {
  Object.defineProperty(window, 'api', {
    configurable: true,
    value: {
      platform: { get: () => ({ platform }) },
      settings: { get: () => Promise.resolve(initialSettings), update: () => Promise.resolve(initialSettings) },
      runtime: { call: () => Promise.resolve({ ok: false, error: 'Orca Electron runtime unavailable in Pivot2' }) },
    },
  })
}
