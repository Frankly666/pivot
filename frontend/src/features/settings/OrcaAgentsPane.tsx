/* Pivot2 settings · agents / execution-machine configuration.
 *
 * Replaces the old ExecutorsPane configuration flow with Orca's own AgentsPane, mounted
 * unmodified from the vendored Orca source. The settings dialog chrome (left nav, dialog) stays
 * Pivot2's; only this right-hand pane changes.
 *
 * Orca: src/renderer/src/components/settings/agents/AgentsPane.tsx (HEAD 29a39828)
 * Local side only: hostScope is LOCAL_SETTINGS_HOST_SCOPE; no remote-machine wiring.
 */
import { useAppStore } from '@/store/index'
import { AgentsPane } from '@/components/settings/agents/AgentsPane'
import { LOCAL_SETTINGS_HOST_SCOPE } from '@/components/settings/host-scope/settings-host-scope'
import { buildDefaultSettings } from '../../vendor/orca/src/shared/settings/default-global-settings'
import type { GlobalSettings } from '../../vendor/orca/src/shared/settings/global-settings-types'
import type { ScreenProps } from '../../registry/types'

/** Legacy shell worker-surface props are accepted but unused: the Orca pane renders itself. */
export type OrcaAgentsPaneProps = ScreenProps & {
  readonly fullPage?: boolean
  readonly onClose?: () => void
}

/** Orca's default settings, so switches/rows keep their own source-defined initial display state. */
function defaultGlobalSettings(): GlobalSettings {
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

/** Local-only display state: no kernel writes, no invented saved configuration. */
function updateSettings(updates: Partial<GlobalSettings>): void {
  useAppStore.setState((state: { settings?: GlobalSettings | null }) => ({
    settings: { ...(state.settings ?? defaultGlobalSettings()), ...updates },
  }))
}

export default function OrcaAgentsPane(_props: OrcaAgentsPaneProps): React.JSX.Element {
  const settings = useAppStore((state) => state.settings) as GlobalSettings | null | undefined
  return (
    <div data-orca-agents="" className="orca-agents-pane">
      <AgentsPane
        settings={settings ?? defaultGlobalSettings()}
        updateSettings={updateSettings}
        hostScope={LOCAL_SETTINGS_HOST_SCOPE}
      />
    </div>
  )
}
