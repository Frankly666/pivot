/** Structured TaskEventDto path/+N/−M preferred over summary regex. */
import { describe, expect, it } from "vitest"
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import type { TaskEventDto } from "../src/contracts/api"
import { hasDiffCounts, readDiffHint } from "../src/features/mission/timelineDiff"
import { TaskTimeline } from "../src/features/mission/TaskTimeline"

const base = (over: Partial<TaskEventDto> = {}): TaskEventDto => ({
  id: "evt_1",
  kind: "job_leased",
  summary: "工具完成",
  actor: "wrk_1",
  occurred_at: "2026-12-08T00:00:00Z",
  ...over,
})

describe("structured Diff DTO", () => {
  it("prefers DTO fields over summary regex", () => {
    const hint = readDiffHint(
      base({
        summary: "changed foo.ts +99 -88",
        path: "src/real.ts",
        additions: 2,
        deletions: 1,
      }),
    )
    expect(hint).toEqual({
      path: "src/real.ts",
      additions: 2,
      deletions: 1,
      failed: false,
      structured: true,
    })
    expect(hasDiffCounts(hint!)).toBe(true)
  })

  it("path-only structured event does not invent +0/−0 counts", () => {
    const hint = readDiffHint(base({ path: "src/only.ts", summary: "读取 src/only.ts" }))
    expect(hint?.structured).toBe(true)
    expect(hint?.path).toBe("src/only.ts")
    expect(hint?.additions).toBeNull()
    expect(hint?.deletions).toBeNull()
    expect(hasDiffCounts(hint!)).toBe(false)
  })

  it("falls back to summary regex when DTO fields absent", () => {
    const hint = readDiffHint(base({ summary: "patched src/app.ts +4 -2" }))
    expect(hint?.structured).toBe(false)
    expect(hint?.path).toBe("src/app.ts")
    expect(hint?.additions).toBe(4)
    expect(hint?.deletions).toBe(2)
  })

  it("ToolActivityCard renders structured +N/−M from DTO", () => {
    const html = renderToStaticMarkup(
      createElement(TaskTimeline, {
        events: [
          base({
            kind: "job_leased",
            path: "src/x.ts",
            additions: 5,
            deletions: 1,
            summary: "写入 src/x.ts",
          }),
        ],
      }),
    )
    expect(html).toContain('data-diff-stat="structured"')
    expect(html).toContain("+5")
    expect(html).toContain("−1")
    expect(html).toContain("src/x.ts")
  })
})
