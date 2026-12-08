/**
 * Diff / work-group hints for TaskEventDto.
 * Prefer structured path/additions/deletions when the API supplies them from ledger
 * events.detail. Summary regex is a fallback only — never invent numbers.
 */
import type { TaskEventDto } from '../../contracts/api'

export interface DiffHint {
  readonly additions: number | null
  readonly deletions: number | null
  readonly path: string | null
  readonly failed: boolean
  /** True when additions/deletions came from DTO fields (not summary regex). */
  readonly structured: boolean
}

const DIFF_COUNT = /(?:\+(\d+)\s*[-−–](\d+))|(?:(\d+)\s*additions?\s*,\s*(\d+)\s*deletions?)/i
const DIFF_PATH = /(?:^|[\s(（])((?:[\w.@-]+\/)+[\w.@-]+|\b[\w-]+\.(?:ts|tsx|js|jsx|py|md|css|json|go|rs|sql|yaml|yml)\b)/i
const FAILURE = /(失败|错误|异常|fail(?:ed|ure)?|error|denied|timeout|超时)/i

function structuredPath(event: TaskEventDto): string | null {
  const raw = event.path
  return typeof raw === 'string' && raw.trim() ? raw.trim() : null
}

function structuredCount(value: number | null | undefined): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

export function readDiffHint(event: TaskEventDto): DiffHint | null {
  const summary = event.summary ?? ''
  const failed = FAILURE.test(summary) || FAILURE.test(event.kind)
  const sPath = structuredPath(event)
  const sAdd = structuredCount(event.additions)
  const sDel = structuredCount(event.deletions)
  if (sPath !== null || sAdd !== null || sDel !== null) {
    return {
      path: sPath,
      additions: sAdd,
      deletions: sDel,
      failed,
      structured: true,
    }
  }
  const counts = DIFF_COUNT.exec(summary)
  const path = DIFF_PATH.exec(summary)?.[1] ?? null
  if (!counts && !path) return null
  return {
    additions: counts ? Number(counts[1] ?? counts[3] ?? 0) : null,
    deletions: counts ? Number(counts[2] ?? counts[4] ?? 0) : null,
    path,
    failed,
    structured: false,
  }
}

/** Mono compact count in the same visual family as the donor diff label. */
export function formatDiffCount(value: number): string {
  if (value < 1000) return String(value)
  if (value < 999_500) return `${Math.round(value / 100) / 10}k`
  if (value < 999_500_000) return `${Math.round(value / 100_000) / 10}m`
  return `${Math.round(value / 100_000_000) / 10}b`
}

export function workGroupFailure(summary: string): boolean {
  return FAILURE.test(summary)
}

/** Whether DiffStatLabel should render +N/−M (needs both counts). */
export function hasDiffCounts(hint: DiffHint): boolean {
  return hint.additions !== null && hint.deletions !== null
}
