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
import { TooltipProvider } from '@/components/ui/tooltip'
import { LOCAL_SETTINGS_HOST_SCOPE } from '@/components/settings/host-scope/settings-host-scope'
import { readLocalSettings } from '../../vendor/orca/src/renderer/src/store/local-settings-storage'
import type { GlobalSettings } from '../../vendor/orca/src/shared/settings/global-settings-types'
import type { ScreenProps } from '../../registry/types'

/** Legacy shell worker-surface props are accepted but unused: the Orca pane renders itself. */
export type OrcaAgentsPaneProps = ScreenProps & {
  readonly fullPage?: boolean
  readonly onClose?: () => void
}

/** Orca's settings:set equivalent: the store's updateSettings writes to localStorage. */
function updateSettings(updates: Partial<GlobalSettings>): void {
  void useAppStore.getState().updateSettings(updates)
}

export default function OrcaAgentsPane(_props: OrcaAgentsPaneProps): React.JSX.Element {
  const settings = useAppStore((state) => state.settings) as GlobalSettings | null | undefined
  return (
    <div data-orca-agents="" className="settings-view-shell orca-agents-pane">
      {/* Orca's `settings-view-shell` root keeps its settings density rules scoped to this page.
       * The content column is a direct, non-aside child so `> :not(aside)` matches the same
       * descendants as Orca's renderSettingsPage() root. The TooltipProvider lives inside that
       * column so it cannot sit between the shell and its content and break it. Radix portals
       * render into document.body instead; `usePortalContainer()` tags ONLY Orca's portal
       * wrappers with `[data-orca-portal]`, the CSS/utility scope host for the portaled content. */}
      <div>
        {/* Orca's App.tsx wraps the shell in TooltipProvider; scope it to the pane. */}
        <TooltipProvider>
          <AgentsPane
            settings={settings ?? readLocalSettings()}
            updateSettings={updateSettings}
            hostScope={LOCAL_SETTINGS_HOST_SCOPE}
          />
        </TooltipProvider>
      </div>
    </div>
  )
}
