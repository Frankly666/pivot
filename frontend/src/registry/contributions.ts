import type { CardAction, PluginCatalogDto, TaskDetailDto, WorkItemDto } from '../contracts/api'
import reportPlugin from './builtin-report.json'

// Slots are registered by the host. A manifest, private import or generated
// message cannot supply a component, URL, handler, icon or privileged verb.
const report = {
  navigation: { slot: 'sidebar.plugins', label: '研究插件' },
  result: {
    slot: 'dialog.task.result',
    id: /^followup:dig-deeper:[0-9a-f]{64}$/,
    label: '据此再深挖',
  },
} as const

export function researchShortcut(catalog: readonly PluginCatalogDto[]) {
  const matches = catalog.filter(p => p.name === reportPlugin.name)
  return matches.length === 1 && matches[0].access === 'readonly' && matches[0].outputs?.includes('report')
    ? { ...report.navigation, plugin: reportPlugin.name } : undefined
}

export function resultAction(item: WorkItemDto, detail: TaskDetailDto | null): CardAction | undefined {
  const source = detail?.task
  if (!source || !item.id || !item.session_id || source.id !== item.id || source.session_id !== item.session_id ||
    source.iteration !== item.iteration || source.updated_at !== item.updated_at ||
    !source.latest_result?.trim() || source.latest_result !== item.latest_result ||
    source.plugin !== reportPlugin.name || item.plugin !== reportPlugin.name || source.state !== 'done' || item.state !== 'done' ||
    source.access !== 'readonly' || item.access !== 'readonly' || !Array.isArray(detail.result_actions)) return
  // One known intent today. A duplicate revision, conflicting label or
  // unrecognised shape is never a second button or a generic chat followup.
  const candidates = detail.result_actions.filter(a => typeof a?.id === 'string' && report.result.id.test(a.id))
  const action = candidates[0]
  if (candidates.length !== 1 || action.kind !== 'followup' || action.label !== report.result.label ||
    action.tone !== 'default' || typeof action.confirm !== 'string' || !action.confirm.trim() ||
    action.confirm.length > 100 || action.input != null || action.href != null) return
  return action
}
