/**
 * Best-effort reading of tool activity from the CURRENT TaskEventDto
 * ({ id, kind, summary, actor, occurred_at }). There is no path / additions / deletions
 * field in the schema, so nothing is invented: patterns in `summary` are hints only.
 * Callers must render an honest unavailable state when the hint is absent.
 */
import type { TaskEventDto } from '../../contracts/api'

export interface DiffHint {
  readonly additions: number
  readonly deletions: number
  readonly path: string | null
  readonly failed: boolean
}

const DIFF_COUNT = /(?:\+(\d+)\s*[-−–](\d+))|(?:(\d+)\s*additions?\s*,\s*(\d+)\s*deletions?)/i
const DIFF_PATH = /(?:^|[\s(（])((?:[\w.@-]+\/)+[\w.@-]+|\b[\w-]+\.(?:ts|tsx|js|jsx|py|md|css|json|go|rs|sql|yaml|yml)\b)/i
const FAILURE = /(失败|错误|异常|fail(?:ed|ure)?|error|denied|timeout|超时)/i

export function readDiffHint(event: TaskEventDto): DiffHint | null {
  const summary = event.summary ?? ''
  const counts = DIFF_COUNT.exec(summary)
  const path = DIFF_PATH.exec(summary)?.[1] ?? null
  const failed = FAILURE.test(summary) || FAILURE.test(event.kind)
  if (!counts && !path) return null
  return {
    additions: Number(counts?.[1] ?? counts?.[3] ?? 0),
    deletions: Number(counts?.[2] ?? counts?.[4] ?? 0),
    path,
    failed,
  }
}

/** Mono compact count in the same visual family as the donor diff label, on Pivot DTOs. */
export function formatDiffCount(value: number): string {
  if (value < 1000) return String(value)
  if (value < 999_500) return `${Math.round(value / 100) / 10}k`
  if (value < 999_500_000) return `${Math.round(value / 100_000) / 10}m`
  return `${Math.round(value / 100_000_000) / 10}b`
}

export function workGroupFailure(summary: string): boolean {
  return FAILURE.test(summary)
}
