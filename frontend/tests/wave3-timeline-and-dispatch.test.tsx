import { readFileSync } from 'node:fs'
import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import type { GateDto, WorkItemDto } from '../src/contracts/api'
import { InlineDispatchCard } from '../src/features/mission/InlineDispatchCard'
import { MarkdownCodeBlock } from '../src/features/mission/MarkdownCodeBlock'
import { TurnActivityLine } from '../src/features/mission/TurnActivityLine'

const now = '2026-12-30T00:00:00.000Z'
const task: WorkItemDto = {
  id: 'PIV-128', session_id: 'user:primary', state: 'waiting', plugin: 'code-worker', access: 'worktree', repo: 'pivot', priority: 0,
  goal: '完成后台派单', latest_result: null, progress_summary: '等待审批', blocker: null, next_action: null, artifacts: [], iteration: 1,
  parent_task_id: null, after_task_id: null, created_at: now, updated_at: now,
}
const gate: GateDto = { id: 'gate-1', session_id: 'user:primary', task_id: task.id, kind: 'approval', payload: { summary: '确认继续执行' }, state: 'open', expires_at: null, resolved_by: null, created_at: now }

describe('Wave 3 timeline, dispatch and markdown primitives', () => {
  it('shows real live phases and one loader', () => {
    const html = renderToStaticMarkup(<TurnActivityLine status={{ turnId: 't', taskId: null, phase: 'tool_running', label: '检索中', steps: [{ id: 's', tool: 'search', kind: 'search', label: '查找上下文', status: 'running' }], startedAt: 0, updatedAt: 1000 }} />)
    expect(html).toContain('理解目标')
    expect(html).toContain('检索上下文 / 能力目录')
    expect(html).toContain('data-live="true"')
    expect((html.match(/data-curve-loader/g) || []).length).toBe(1)
  })

  it('renders a completed summary and expandable timeline facts', () => {
    const html = renderToStaticMarkup(<TurnActivityLine defaultOpen status={{ turnId: 't', taskId: null, phase: 'done', label: '完成', steps: [{ id: 's', tool: 'search', kind: 'search', label: '查找上下文', status: 'done', duration_ms: 1200 }], startedAt: 0, updatedAt: 5200, endedAt: 5200 }} />)
    expect(html).toContain('已完成 1 步')
    expect(html).toContain('执行时间轴')
    expect(html).toContain('查找上下文')
  })

  it('binds approval copy and task detail affordances', () => {
    const html = renderToStaticMarkup(<InlineDispatchCard task={task} gates={[gate]} onAction={vi.fn(async () => undefined)} onOpenTask={vi.fn()} />)
    expect(html).toContain('待审批')
    expect(html).toContain('批准')
    expect(html).toContain('拒绝')
    expect(html).toContain('详情 / Diff')
  })

  it('folds long code and exposes the latest-content capsule wording', () => {
    const code = Array.from({ length: 24 }, (_, index) => `line-${index + 1}`).join('\n')
    const html = renderToStaticMarkup(<MarkdownCodeBlock code={code} language="ts" />)
    expect(html).toContain('24 行')
    expect(html).toContain('展开全部 24 行')
    expect(html).toContain('md-code__lang')
    const surface = readFileSync(new URL('../src/features/mission/OrcaTranscriptSurface.tsx', import.meta.url), 'utf8')
    expect(surface).toContain('有新内容')
  })
})
