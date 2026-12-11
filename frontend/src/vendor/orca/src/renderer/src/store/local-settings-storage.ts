/* Pivot2 vendor bridge: local, browser-persisted settings for the vendored agents pane.
 *
 * Orca writes local settings through IPC (create-settings-slice.ts:persistSettingsUpdates →
 * worktree-visibility-settings-write.ts:writeLocalSettings → window.api.settings.set →
 * settings:set IPC → store.updateSettingsAndFlush). Pivot2 has no Electron main process, so the
 * equivalent "write it down, read it back after a reload" step is localStorage. Only the browser
 * side is replaced; Orca's own GlobalSettings shape and mutation helpers stay in charge. */
import { buildDefaultSettings } from '../../../shared/settings/default-global-settings'
import type { GlobalSettings } from '../../../shared/settings/global-settings-types'
import { isTuiAgent } from '../../../shared/agent-launch/catalog/tui-agent-config'
import type { TuiAgent } from '../../../shared/agent-launch/catalog/tui-agent'

/** One key so a reload reads exactly what a write acknowledged. */
export const LOCAL_SETTINGS_STORAGE_KEY = 'pivot2:orca-agent-settings:v1'
/** A complete local detection inventory is keyed by this context in Orca's store. */
export const LOCAL_INVENTORY_CONTEXT_KEY = 'host\0all-agents'

export function defaultGlobalSettings(): GlobalSettings {
  return buildDefaultSettings({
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
}

/** Overrides are the complete command used by local detection (Orca's main preflight does this). */
export function agentDetectCommand(settings: GlobalSettings, agent: string): string {
  return settings.agentCmdOverrides?.[agent as keyof GlobalSettings['agentCmdOverrides']]?.trim() || ''
}

function storage(): Storage | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage
  } catch {
    return null
  }
}

export function readLocalSettings(): GlobalSettings {
  const defaults = defaultGlobalSettings()
  const store = storage()
  if (!store) return defaults
  try {
    const raw = store.getItem(LOCAL_SETTINGS_STORAGE_KEY)
    if (!raw) return defaults
    const saved: unknown = JSON.parse(raw)
    // Merge over Orca's own defaults so a new Orca key never arrives undefined.
    return saved && typeof saved === 'object'
      ? ({ ...defaults, ...(saved as Partial<GlobalSettings>) } as GlobalSettings)
      : defaults
  } catch {
    return defaults
  }
}

export function writeLocalSettings(updates: Partial<GlobalSettings>): GlobalSettings {
  const next = { ...readLocalSettings(), ...updates } as GlobalSettings
  const store = storage()
  if (store) {
    try {
      store.setItem(LOCAL_SETTINGS_STORAGE_KEY, JSON.stringify(next))
    } catch {
      // Storage full or unavailable: keep the acknowledged in-memory value, no invented disk write.
    }
  }
  return next
}

/**
 * Local CLI probe. Orca's main process resolves each catalog entry's detect command against the
 * login-shell PATH. A browser cannot spawn a process: the only CLI commands this app can truthfully
 * claim are the ones the user entered as a command override (the "installed outside PATH" field in
 * Orca's AgentCatalogRow). No installed list is fabricated and no remote host is consulted.
 */
export function detectLocalAgents(settings: GlobalSettings): TuiAgent[] {
  const commands = settings.agentCmdOverrides ?? {}
  const ids: TuiAgent[] = []
  for (const [agent, command] of Object.entries(commands)) {
    if (isTuiAgent(agent) && typeof command === 'string' && command.trim()) ids.push(agent)
  }
  return ids
}
