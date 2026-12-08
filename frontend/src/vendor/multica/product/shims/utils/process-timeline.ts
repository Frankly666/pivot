// @ts-nocheck
export type ProcessEvent = any
export type ProcessGroupActor = { type: string; id: string; name: string; avatarUrl?: string }
export type ActivityStreamRow = any
export function groupProcessEvents(events: readonly any[]) { return events }
export function summarizeProcessGroup(events: readonly any[]) { return { actors: [] as ProcessGroupActor[], label: String(events.length), timeSpan: '' } }
export function resolveProcessGroupDisplay(events: readonly any[]) { return summarizeProcessGroup(events) }
export function sliceActivityStream(events: readonly any[], n = 4) { return events.slice(-n) }
export const MAX_SUMMARY_AVATARS = 3
