import type { OrcaTranscriptRow, OrcaTurnSlot } from './orcaTurnSlots'

interface OrcaRowMetrics {
  readonly role: string
  readonly textLines: number
  readonly imageCount: number
  readonly toolCount: number
  readonly subagentGroupCount: number
  readonly backgroundTaskCount: number
}

export const rendersProse = (row: OrcaTranscriptRow): boolean =>
  row.kind === 'message' && row.message.role !== 'user' && (row.message.text.length > 0 || row.message.tools.length > 0)

function estimateTextLines(markdown: string, charsPerLine = 96): number {
  if (!markdown.length) return 0
  let lines = 0
  let start = 0
  for (let index = 0; index <= markdown.length; index += 1) {
    if (index === markdown.length || markdown.charCodeAt(index) === 10) {
      lines += Math.max(1, Math.ceil((index - start) / charsPerLine)); start = index + 1
    }
  }
  return lines
}

export function orcaRowMetrics(row: OrcaTranscriptRow): OrcaRowMetrics {
  if (row.kind === 'roster') return { role: 'tool', textLines: 0, imageCount: 0, toolCount: 0, subagentGroupCount: 1, backgroundTaskCount: 0 }
  if (row.kind === 'run') return { role: 'tool', textLines: 0, imageCount: 0, toolCount: row.calls.length, subagentGroupCount: 0, backgroundTaskCount: 0 }
  return { role: row.message.role, textLines: estimateTextLines(row.message.text), imageCount: 0,
    toolCount: row.message.tools.length, subagentGroupCount: 0, backgroundTaskCount: 0 }
}

const drawsWork = (metrics: OrcaRowMetrics) => metrics.toolCount + metrics.subagentGroupCount + metrics.backgroundTaskCount > 0
const metricsDrawProse = (metrics: OrcaRowMetrics) => metrics.role !== 'reasoning' && (metrics.textLines > 0 || metrics.imageCount > 0)
const metricsEndOnWork = (metrics: OrcaRowMetrics) => metrics.role === 'reasoning' ||
  ((metrics.role === 'assistant' || metrics.role === 'system') && drawsWork(metrics))
const metricsDrawOnlyWork = (metrics: OrcaRowMetrics) => metrics.role === 'reasoning' || (!metricsDrawProse(metrics) && drawsWork(metrics))

export function orcaSlotEndsOnBar(slot: OrcaTurnSlot): boolean {
  return slot.status !== null && (slot.statusAbove !== true || !slot.drawsRow)
}
function opensJoined(slot: OrcaTurnSlot | undefined, ownBar: boolean, turnKey: string | undefined): boolean {
  if (!slot || !(ownBar || slot.status === null || slot.statusAbove !== true) || !slot.drawsRow) return false
  return slot.turnKey === turnKey && metricsDrawOnlyWork(orcaRowMetrics(slot.row))
}
export function markBarJoins(slots: readonly OrcaTurnSlot[]): void {
  slots.forEach((slot, index) => {
    if (slot.status === null) return
    const joins = slot.statusAbove === true && slot.drawsRow
      ? opensJoined(slot, true, slot.turnKey)
      : orcaSlotEndsOnBar(slot) && opensJoined(slots[index + 1], false, slot.turnKey)
    if (joins) slot.barJoinsBelow = true
  })
}
function endsWorkAboveReply(slot: OrcaTurnSlot, next: OrcaTurnSlot): boolean {
  return slot.drawsRow && (slot.status === null || slot.statusAbove === true) &&
    metricsEndOnWork(orcaRowMetrics(slot.row)) && metricsDrawProse(orcaRowMetrics(next.row))
}
export function markContinuations(slots: readonly OrcaTurnSlot[], turnIsOpen: (key: string) => boolean): void {
  for (let index = 0; index < slots.length - 1; index += 1) {
    const slot = slots[index]!, next = slots[index + 1]!
    if (slot.turnKey === undefined || next.turnKey !== slot.turnKey ||
      !(next.row.kind === 'message' && (next.row.message.role === 'assistant' || next.row.message.role === 'reasoning')) || !next.drawsRow) continue
    slot.continuesTurn = true
    if ((slot.row.kind === 'message' && slot.row.message.role === 'user') || orcaSlotEndsOnBar(slot) ||
      (turnIsOpen(slot.turnKey) && endsWorkAboveReply(slot, next))) slot.endsBlock = true
  }
}
