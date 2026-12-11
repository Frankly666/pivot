/* Pivot2 vendor bridge: apply Orca's local 'settings.mutateAgentLaunch' mutation in the browser.
 * Orca: src/main/runtime/client/settings/runtime-client-settings.ts mutates client settings on the
 * host; here the same pure shared helper writes to localStorage and republishes the store state. */
import { agentLaunchSettingsMutationUpdates } from '../../../shared/agent-launch/choices/agent-launch-settings'
import type { AgentLaunchSettingsMutation } from '../../../shared/agent-launch/choices/agent-launch-settings'
import type { GlobalSettings } from '../../../shared/settings/global-settings-types'
import type { TuiAgent } from '../../../shared/agent-launch/catalog/tui-agent'
import { useAppStore } from './index'
import { defaultGlobalSettings, detectLocalAgents, writeLocalSettings } from './local-settings-storage'

const platform = typeof navigator !== 'undefined' && /Win/i.test(navigator.platform) ? 'win32' : 'linux'

export function persistLocalAgentLaunchMutation(
  mutation: AgentLaunchSettingsMutation
): GlobalSettings {
  const current = useAppStore.getState().settings ?? defaultGlobalSettings()
  const updates = agentLaunchSettingsMutationUpdates(current, mutation, platform)
  const next = writeLocalSettings(updates)
  useAppStore.setState({
    settings: next,
    detectedAgentIds: localDetected(next),
    localDetectedAgentIdsByContext: {
      ...(useAppStore.getState().localDetectedAgentIdsByContext ?? {}),
      'host\0all-agents': localDetected(next),
      host: localDetected(next),
    },
  })
  return next
}

function localDetected(settings: GlobalSettings): TuiAgent[] {
  return detectLocalAgents(settings)
}
