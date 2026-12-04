import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import type { CardAction, GateDto, WorkItemDto } from '../src/contracts/api'
import { actionContext, cardActions } from '../src/features/mission/cardActions'
import { classifyBucket } from '../src/lib/missionCounts'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import { MissionCard } from '../src/features/mission/MissionCard'
import { MissionBoardColumn } from '../src/features/mission/MissionBoardColumn'
import MissionControlStage from '../src/features/mission/MissionControlStage'
import { activeWorkerCount, ConsoleTopbar } from '../src/ui/ConsoleTopbar'
import { CardActionBar } from '../src/ui/CardActionBar'
import { INITIAL_STATE } from '../src/lib/store'

const EMPTY_DRAFT = { draft: '', pending: false, failed: null, error: null }

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'done', plugin: 'x', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '2026-12-05T00:00:00Z', updated_at: '2026-12-05T00:00:00Z',
    ...overrides,
  }
}

function gate(kind: GateDto['kind'], taskId: string | null = 'tsk_1'): GateDto {
  return { id: `gat_${kind}`, session_id: 'user:primary', task_id: taskId, kind, payload: { question: '要回答什么？' }, state: 'open', expires_at: null, resolved_by: null, created_at: '2026-12-05T00:00:00Z' }
}

const ids = (actions: readonly CardAction[]) => actions.map((a) => a.id)

describe('cardActions projection (transitional, no semantics leak to the renderer)', () => {
  it('projects approval, review and clarify gates with their own shapes', () => {
    const approval = cardActions(item({ state: 'waiting' }), [gate('approval')])
    expect(ids(approval)).toEqual(['gate:approve', 'gate:reject', 'quick'])
    expect(approval[0]).toMatchObject({ kind: 'command', tone: 'primary' })
    expect(approval[0].input).toBeUndefined()
    expect(approval[1].confirm).toBeTruthy()

    const review = cardActions(item({ state: 'waiting' }), [gate('review')])
    expect(ids(review)).toEqual(['gate:accept', 'gate:rework', 'quick'])
    expect(review[1].input).toMatchObject({ required: true })

    const clarify = cardActions(item({ state: 'waiting' }), [gate('clarify')])
    expect(ids(clarify)).toEqual(['gate:answer', 'quick'])
    expect(clarify[0].input).toMatchObject({ required: true })
  })

  it('projects cancel only while running, links for artifacts, and the quick input only for continuable states', () => {
    expect(ids(cardActions(item({ state: 'working' }), []))).toEqual(['cancel'])
    expect(cardActions(item({ state: 'working' }), [])[0]).toMatchObject({ tone: 'danger' })
    expect(cardActions(item({ state: 'working' }), [])[0].confirm).toBeTruthy()
    expect(ids(cardActions(item({ state: 'queued' }), []))).toEqual(['cancel'])

    const withArtifacts = cardActions(item({ artifacts: [
      { kind: 'report', uri: '/api/v1/user/artifacts/a', sha256: 'a', title: '报告' },
      { kind: 'file', uri: '/api/v1/user/artifacts/b', sha256: 'b', title: '附件' },
    ] }), [])
    expect(ids(withArtifacts)).toEqual(['artifact:a', 'artifact:b', 'quick'])
    expect(withArtifacts[0]).toMatchObject({ kind: 'link', href: '/api/v1/user/artifacts/a', label: '报告' })

    for (const state of ['done', 'waiting', 'failed', 'cancelled'] as const) {
      expect(ids(cardActions(item({ state }), []))).toContain('quick')
    }
    expect(ids(cardActions(item({ state: 'done' }), []))).toEqual(['quick'])
  })

  it('ignores closed gates and gates of other tasks', () => {
    expect(ids(cardActions(item({ state: 'waiting' }), [{ ...gate('approval'), state: 'resolved' }]))).toEqual(['quick'])
    expect(ids(cardActions(item({ state: 'waiting' }), [gate('approval', 'tsk_other')]))).toEqual(['quick'])
  })

  it('binds the execution context from the task and its open gate', () => {
    const approval = cardActions(item({ state: 'waiting' }), [gate('approval')])
    expect(actionContext(item({ state: 'waiting' }), [gate('approval')], approval[0])).toEqual({ taskId: 'tsk_1', gateId: 'gat_approval', decision: 'approve' })
    expect(actionContext(item({ state: 'waiting' }), [gate('approval')], approval[1])).toEqual({ taskId: 'tsk_1', gateId: 'gat_approval', decision: 'reject' })
    const cancel = cardActions(item({ state: 'working' }), [])[0]
    expect(actionContext(item({ state: 'working' }), [], cancel)).toEqual({ taskId: 'tsk_1', gateId: null })
  })
})

describe('CardActionBar renders by kind only', () => {
  const render = (actions: readonly CardAction[]) => renderToStaticMarkup(createElement(CardActionBar, { actions, context: { taskId: 'tsk_1', gateId: null }, onRun: () => undefined }))

  it('shows immediate commands as buttons and confirmed ones behind a second step', () => {
    const html = render([
      { id: 'a', kind: 'command', label: '甲', tone: 'primary' },
      { id: 'b', kind: 'command', label: '乙', tone: 'danger', confirm: '确认吗？' },
    ])
    expect(html).toContain('card-action--primary')
    expect(html).toContain('card-action--danger')
    expect(html).toContain('>甲</button>')
    expect(html).toContain('>乙</button>')
    expect(html).not.toContain('确认吗？')
  })

  it('shows an input action as an always-visible field when inline, and hides it otherwise', () => {
    const field: CardAction = { id: 'f', kind: 'followup', label: '追加指令', tone: 'default', input: { placeholder: '追加…', required: true } }
    expect(render([field])).not.toContain('placeholder="追加…"')
    const inline = renderToStaticMarkup(createElement(CardActionBar, { actions: [field], context: { taskId: 'tsk_1', gateId: null }, inline: true, onRun: () => undefined }))
    expect(inline).toContain('placeholder="追加…"')
    expect(inline).toContain('card__quick-send')
    const labelled = renderToStaticMarkup(createElement(CardActionBar, { actions: [field], context: { taskId: 'tsk_1', gateId: null }, inline: true, labelled: true, onRun: () => undefined }))
    expect(labelled).toContain('card__inline-form')
    expect(labelled).toContain('>追加指令</button>')
  })

  it('renders a link as a real anchor with the resolved href, and as a button without a resolver', () => {
    const link: CardAction = { id: 'artifact:a', kind: 'link', label: '报告', tone: 'default', href: '/api/v1/user/artifacts/a' }
    const anchor = renderToStaticMarkup(createElement(CardActionBar, { actions: [link], context: { taskId: 'tsk_1', gateId: null }, onRun: () => undefined, resolveHref: (href) => `/pivot2${href}` }))
    expect(anchor).toContain('href="/pivot2/api/v1/user/artifacts/a"')
    expect(anchor).toContain('target="_blank"')
    expect(anchor).toContain('rel="noopener noreferrer"')
    expect(anchor).not.toContain('<button')
    expect(render([link])).toContain('<button')
  })

  it('contains no decision vocabulary of its own', () => {
    const source = renderToStaticMarkup(createElement(CardActionBar, { actions: [], context: { taskId: null, gateId: null }, onRun: () => undefined }))
    for (const word of ['批准', '驳回', '采纳', '返工', '中断']) expect(source).not.toContain(word)
  })
})

describe('wall rendering', () => {
  const card = (it: WorkItemDto, gates: readonly GateDto[] = []) => renderToStaticMarkup(createElement(MissionCard, {
    item: it, gates, connected: true, draft: EMPTY_DRAFT, onDraftChange: () => undefined, onRunAction: () => undefined, onOpenDetail: () => undefined,
  }))

  it('promotes only gate cards and gives every continuable card a quick input', () => {
    expect(card(item({ state: 'waiting' }), [gate('approval')])).toContain('card--decision')
    expect(card(item({ state: 'waiting' }), [gate('approval')])).toContain('card__divider')
    expect(card(item({ state: 'waiting' }), [gate('approval')])).toContain('批准执行')
    const quiet = card(item({ state: 'done' }))
    expect(quiet).toContain('card--quiet')
    expect(quiet).not.toContain('card__divider')
    expect(quiet).toContain('card__quick-input')
    expect(card(item({ state: 'working' }))).not.toContain('card__quick-input')
    // Running tasks keep a (secondary, confirmed) cancel; it is not a promoted decision strip.
    const running = card(item({ state: 'working' }))
    expect(running).toContain('中断')
    expect(running).toContain('card__command-wrap')
    expect(running).not.toContain('card--decision')
  })

  it('keeps the plugin id in the bottom meta line and renders the summary as inline Markdown', () => {
    const html = card(item({ plugin: 'research', latest_result: '负责人是**周铭**，见 `t8.md` 与 [原文](https://example.invalid/a)。' }))
    expect(html).toContain('card__meta-text')
    expect(html).toContain('research')
    expect(html).toContain('<strong>周铭</strong>')
    expect(html).toContain('<code class="md-inline-code">t8.md</code>')
    expect(html).toContain('<a href="https://example.invalid/a" target="_blank" rel="noreferrer">原文</a>')
    // Inline only: a card summary never turns into block elements.
    expect(html).not.toContain('<p class="md-paragraph">')
  })

  it('shows one artifact chip plus a +N counter', () => {
    const html = card(item({ artifacts: [
      { kind: 'report', uri: '/api/v1/user/artifacts/a', sha256: 'a', title: '第一份报告' },
      { kind: 'report', uri: '/api/v1/user/artifacts/b', sha256: 'b', title: '第二份' },
      { kind: 'report', uri: '/api/v1/user/artifacts/c', sha256: 'c', title: '第三份' },
    ] }))
    expect(html).toContain('第一份报告')
    // A product chip is a real link whose href went through the resolver, opened in a new window.
    expect(html).toContain('class="art-chip" title="第一份报告" href="/api/v1/user/artifacts/a"')
    expect(html).toContain('target="_blank"')
    const resolved = renderToStaticMarkup(createElement(MissionCard, {
      item: item({ artifacts: [{ kind: 'report', uri: '/api/v1/user/artifacts/a', sha256: 'a', title: '第一份报告' }] }), gates: [], connected: true, draft: EMPTY_DRAFT,
      onDraftChange: () => undefined, onRunAction: () => undefined, onOpenDetail: () => undefined, resolveHref: (href) => `/pivot2${href}`,
    }))
    expect(resolved).toContain('href="/pivot2/api/v1/user/artifacts/a"')
    // The other two are not rendered as chips; their names only appear in the +N tooltip.
    expect((html.match(/class="art-chip"/g) ?? []).length).toBe(1)
    expect(html).toContain('+2')
    expect(html).toContain('title="第二份、第三份"')
  })

  it('caps the completed column at 20 cards and says how many are hidden', () => {
    const many = Array.from({ length: 31 }, (_, index) => item({ id: `tsk_${index}`, updated_at: `2026-12-05T00:${String(index).padStart(2, '0')}:00Z` }))
    const html = renderToStaticMarkup(createElement(MissionBoardColumn, {
      section: { bucket: 'completed', title: '已完成', items: many }, gates: [], connected: true, drafts: {}, onDraftChange: () => undefined, onRunAction: () => undefined, onOpenDetail: () => undefined,
    }))
    expect((html.match(/data-mission-card-id=/g) ?? []).length).toBe(20)
    expect(html).toContain('还有 11 条已完成任务')
  })

  it('renders a taskless clarify banner with a labelled answer field and keeps the wall when disconnected', () => {
    const view = { ...INITIAL_STATE, connected: true, items: [item()], gates: [gate('clarify', null)] }
    const html = renderToStaticMarkup(createElement(MissionControlStage, { view, dispatch: {} as never, theme: 'light' }))
    expect(html).toContain('data-clarify-gate="gat_clarify"')
    expect(html).toContain('card__inline-form')
    expect(html).toContain('>回答</button>')

    const offline = renderToStaticMarkup(createElement(MissionControlStage, { view: { ...view, connected: false }, dispatch: {} as never, theme: 'light' }))
    expect(offline).toContain('data-mission-offline')
    expect(offline).toContain('重新连接')
    expect(offline).toContain('data-mission-card-id="tsk_1"')
  })
})

describe('terminal outcomes are not "done"', () => {
  it('puts cancelled and failed tasks in their own bucket, never in completed', () => {
    expect(classifyBucket(item({ state: 'done' }))).toBe('completed')
    expect(classifyBucket(item({ state: 'cancelled' }))).toBe('archived')
    expect(classifyBucket(item({ state: 'failed' }))).toBe('archived')
    expect(classifyBucket(item({ state: 'waiting' }))).toBe('attention')
    expect(classifyBucket(item({ state: 'working' }))).toBe('running')

    const proj = buildMissionProjection([
      item({ id: 'a', state: 'done' }),
      item({ id: 'b', state: 'cancelled' }),
      item({ id: 'c', state: 'failed' }),
      item({ id: 'd', state: 'waiting' }),
    ], 'all', '')
    expect(proj.counts).toEqual({ all: 4, attention: 1, running: 0, completed: 1, archived: 2 })
    expect(proj.sections.map((section) => section.bucket)).toEqual(['attention', 'running', 'completed', 'archived'])
    expect(proj.sections.find((section) => section.bucket === 'completed')?.items.map((it) => it.id)).toEqual(['a'])
  })

  it('marks cancelled and failed cards with an explicit state badge and does not dim them as done', () => {
    const cancelled = renderToStaticMarkup(createElement(MissionCard, {
      item: item({ state: 'cancelled' }), gates: [], connected: true, draft: EMPTY_DRAFT,
      onDraftChange: () => undefined, onRunAction: () => undefined, onOpenDetail: () => undefined,
    }))
    expect(cancelled).toContain('class="card__state" data-outcome="cancelled"')
    expect(cancelled).toContain('已取消')
    expect(cancelled).not.toContain('card--done')

    const failed = renderToStaticMarkup(createElement(MissionCard, {
      item: item({ state: 'failed', blocker: '本机 Worker 只接只读任务' }), gates: [], connected: true, draft: EMPTY_DRAFT,
      onDraftChange: () => undefined, onRunAction: () => undefined, onOpenDetail: () => undefined,
    }))
    expect(failed).toContain('class="card__state" data-outcome="failed"')
    expect(failed).toContain('已失败')
    expect(failed).toContain('本机 Worker 只接只读任务')
    expect(failed).not.toContain('card--done')
  })

  it('shows the artifact name truncated next to its size, inside the chip', () => {
    const html = renderToStaticMarkup(createElement(MissionCard, {
      item: item({ artifacts: [{ kind: 'report', uri: '/api/v1/user/artifacts/a', sha256: 'a', title: '读取附件中的会议纪要，提炼会议主题、参会人员、关键结论', size: 14894 }] }),
      gates: [], connected: true, draft: EMPTY_DRAFT, onDraftChange: () => undefined, onRunAction: () => undefined, onOpenDetail: () => undefined,
    }))
    expect(html).toContain('art-chip__name')
    expect(html).toContain('14.5 KiB')
    // The visible chip text is truncated; the full title only lives in the tooltip.
    expect(html).toContain('<span class="art-chip__name">读取附件中的会议纪要，提炼会议主题、…</span>')
    expect(html).toContain('title="读取附件中的会议纪要，提炼会议主题、参会人员、关键结论 · 14.5 KiB"')
  })
})

describe('topbar', () => {
  const base = {
    connected: true, paused: false, onlineWorkers: 2, workerTotal: 3, plugins: [], filter: 'all' as const,
    counts: { all: 5, attention: 1, running: 2, completed: 1, archived: 1 }, searchQuery: '', notesOpen: false, notesText: '', theme: 'light' as const,
    onSelectFilter: () => undefined, onSearchChange: () => undefined, onToggleNotes: () => undefined, onNotesTextChange: () => undefined,
    onSendNotesToComposer: () => undefined, onTogglePause: () => undefined, onToggleTheme: () => undefined, onOpenWorkbench: () => undefined,
    onOpenSettings: () => undefined, onBrandClick: () => undefined,
  }

  it('keeps the offline label and the five filter pills with counts', () => {
    const html = renderToStaticMarkup(createElement(ConsoleTopbar, base))
    expect(html).toContain('在线 · 2 执行机')
    expect(html).toContain('Magpie 工作台')
    for (const label of ['全部', '待拍板', '进行中', '已完成', '已归档']) expect(html).toContain(`<span>${label}</span>`)
    expect((html.match(/role="tab"/g) ?? []).length).toBe(5)
    const offline = renderToStaticMarkup(createElement(ConsoleTopbar, { ...base, connected: false }))
    expect(offline).toContain('离线 · 无真实数据')
  })

  it('counts only workers that are usable and seen within 10 minutes', () => {
    const now = Date.parse('2026-12-05T00:00:00Z')
    const worker = (lastSeen: string | null, extra: Partial<{ paused: boolean; revoked: boolean }> = {}) => ({ id: 'w', name: 'w', labels: {}, capacity: 1, revoked: false, paused: false, last_seen_at: lastSeen, ...extra })
    expect(activeWorkerCount([
      worker('2026-12-04T23:55:00Z'),
      worker('2026-12-04T23:40:00Z'),
      worker('2026-12-04T23:58:00Z', { paused: true }),
      worker('2026-12-04T23:58:00Z', { revoked: true }),
      worker(null),
    ], now)).toBe(1)
  })
})
