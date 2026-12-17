import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import type { CardAction, GateDto, MessageReceiptDto, WorkItemDto } from '../src/contracts/api'
import { actionContext, cardActions, entryLabel } from '../src/features/mission/cardActions'
import { MissionCard, twoLines } from '../src/features/mission/MissionCard'
import { CardSheet, sheetTitle } from '../src/features/mission/CardSheet'
import { BoardArchiveFold } from '../src/features/mission/MissionBoardColumn'
import MissionControlStage from '../src/features/mission/MissionControlStage'
import { MissionComposer } from '../src/features/mission/MissionComposer'
import { ComposerContext } from '../src/features/mission/ComposerContext'
import type { ComposerAttachment } from '../src/features/mission/composerAttachments'
import { composerStatusLine, type ComposerStatusArgs } from '../src/features/mission/composerStatus'
import { composerEnterIntent, sheetKeyIntent } from '../src/features/mission/keyboardIntent'
import { classifyBucket } from '../src/lib/missionCounts'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import { activeWorkerCount, ConsoleTopbar } from '../src/ui/ConsoleTopbar'
import { CardActionBar } from '../src/ui/CardActionBar'
import { INITIAL_STATE } from '../src/lib/store'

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
const card = (it: WorkItemDto, gates: readonly GateDto[] = []) => renderToStaticMarkup(createElement(MissionCard, {
  item: it, gates, connected: true, onOpenDetail: () => undefined,
}))
const noopComposer: Parameters<typeof MissionComposer>[0] = {
  connected: true, activeTurnId: null, seedText: '', tasks: [], preferences: {},
  transport: { attachmentPreview: () => '' }, onUpload: async () => ({ handle: 'h', title: 't', media_type: 'text/plain' as const, size: 1 }),
  onSend: async () => ({ message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: 't', status: 'pending' as const, duplicate: false }),
  onConfigureModel: () => undefined,
}

describe('cardActions projection', () => {
  // SA-62 W-A07: `task:cancel` is a peek-internal sheet command (card face
  // still has no action row); these action-id lists are the peek projection.
  const CANCEL = 'task:cancel'
  it('projects approval, review and clarify gates with their own shapes', () => {
    const approval = cardActions(item({ state: 'waiting' }), [gate('approval')])
    expect(ids(approval)).toEqual(['gate:approve', 'gate:reject', CANCEL, 'quick'])
    expect(approval[0]).toMatchObject({ kind: 'command', tone: 'primary' })
    expect(approval[1].confirm).toBeTruthy()
    expect(ids(cardActions(item({ state: 'waiting' }), [gate('review')]))).toEqual(['gate:accept', 'gate:rework', CANCEL, 'quick'])
    const clarify = cardActions(item({ state: 'waiting' }), [gate('clarify')])
    expect(ids(clarify)).toEqual(['gate:answer', CANCEL, 'quick'])
    expect(clarify[0].input).toMatchObject({ required: true })
  })

  it('opens supplemental sheets while running, links for artifacts, and keeps the quick input', () => {
    expect(ids(cardActions(item({ state: 'working' }), []))).toEqual(['sheet:supplement', CANCEL, 'quick'])
    expect(cardActions(item({ state: 'working' }), [])[0]).toMatchObject({ kind: 'sheet', tone: 'default' })
    expect(ids(cardActions(item({ state: 'queued' }), []))).toEqual(['sheet:supplement', CANCEL, 'quick'])
    const withArtifacts = cardActions(item({ artifacts: [
      { kind: 'report', uri: '/api/v1/user/artifacts/a', sha256: 'a', title: '报告' },
      { kind: 'file', uri: '/api/v1/user/artifacts/b', sha256: 'b', title: '附件' },
    ] }), [])
    expect(ids(withArtifacts)).toEqual(['sheet:detail', 'artifact:a', 'artifact:b', 'quick'])
    expect(ids(cardActions(item({ state: 'done' }), []))).toEqual(['sheet:detail', 'quick'])
    expect(cardActions(item({ state: 'done' }), []).find((action) => action.kind === 'followup')?.label).toBe('补充说明')
  })

  it('ignores closed gates and gates of other tasks', () => {
    expect(ids(cardActions(item({ state: 'waiting' }), [{ ...gate('approval'), state: 'resolved' }]))).toEqual([CANCEL, 'quick'])
    expect(ids(cardActions(item({ state: 'waiting' }), [gate('approval', 'tsk_other')]))).toEqual([CANCEL, 'quick'])
  })

  it('binds the execution context from the task and its open gate', () => {
    const approval = cardActions(item({ state: 'waiting' }), [gate('approval')])
    expect(actionContext(item({ state: 'waiting' }), [gate('approval')], approval[0])).toEqual({ taskId: 'tsk_1', gateId: 'gat_approval', decision: 'approve' })
  })

  it('keeps the official entry wording in cardActions/entryLabel, not on the card face', () => {
    expect(entryLabel(item({ state: 'waiting' }), [gate('approval')])).toBe('打开拍板…')
    expect(entryLabel(item({ state: 'waiting' }), [gate('review')])).toBe('打开验收…')
    expect(entryLabel(item({ state: 'waiting' }), [gate('clarify')])).toBe('补充说明…')
    expect(entryLabel(item({ state: 'working' }), [])).toBe('补充说明…')
    expect(entryLabel(item({ state: 'working', blocker: '缺凭据' }), [])).toBe('补充说明…')
    expect(entryLabel(item({ state: 'done' }), [])).toBe('查看详情…')
    expect(card(item({ state: 'waiting', priority: 0 }), [gate('approval')])).not.toContain('card-action')
    const blocked = card(item({ state: 'working', blocker: '缺凭据' }), [])
    expect(blocked).not.toContain('补充说明…')
    expect(blocked).toContain('受阻')
    expect(card(item({ state: 'waiting', priority: 0 }), [gate('approval')])).toContain('P0')
    expect(card(item({ state: 'done', priority: 2 }), [])).not.toContain('P2')
  })
})

describe('CardActionBar renders by kind only', () => {
  const render = (actions: readonly CardAction[]) => renderToStaticMarkup(createElement(CardActionBar, { actions, context: { taskId: 'tsk_1', gateId: null }, onRun: () => undefined }))
  it('shows immediate commands and confirmed ones behind a second step', () => {
    const html = render([{ id: 'a', kind: 'command', label: '甲', tone: 'primary' }, { id: 'b', kind: 'command', label: '乙', tone: 'danger', confirm: '确认吗？' }])
    expect(html).toContain('card-action--primary')
    expect(html).toContain('>乙</button>')
    expect(html).not.toContain('确认吗？')
  })
  it('renders inline and labelled inputs and real anchors', () => {
    const field: CardAction = { id: 'f', kind: 'followup', label: '补充说明', tone: 'default', input: { placeholder: '追加…', required: true } }
    expect(render([field])).not.toContain('placeholder="追加…"')
    expect(renderToStaticMarkup(createElement(CardActionBar, { actions: [field], context: { taskId: 'tsk_1', gateId: null }, inline: true, onRun: () => undefined }))).toContain('card__quick-send')
    const link: CardAction = { id: 'artifact:a', kind: 'link', label: '报告', tone: 'default', href: '/api/v1/user/artifacts/a' }
    const anchor = renderToStaticMarkup(createElement(CardActionBar, { actions: [link], context: { taskId: 'tsk_1', gateId: null }, onRun: () => undefined, resolveHref: (href: string) => `/pivot2${href}` }))
    expect(anchor).toContain('href="/pivot2/api/v1/user/artifacts/a"')
    expect(anchor).toContain('target="_blank"')
  })
})

describe('official E5 silent card', () => {
  it('keeps only the info shell: head / title / body lines, no kernel chrome', () => {
    const html = card(item({ state: 'working', priority: 1 }))
    expect(html).toContain('status-icon')
    expect(html).toContain('执行中')
    expect(html).toContain('P1')
    expect(html).toContain('card__line')
    expect(html).not.toContain('card__identifier')
    for (const word of ['card__entry', 'card__input-capsule', 'capsule__clip', 'capsule__send', 'card-action--primary', 'card__quick-input', '确认批准']) expect(html).not.toContain(word)
  })
  it('splits long body copy evenly without orphan characters', () => {
    const lines = twoLines('将授权工人向 staging 推送鉴权中间件修复，批准后不可自动撤回。')
    expect(lines).toHaveLength(2)
    expect(Math.abs(lines[0].length - lines[1].length)).toBeLessThan(10)
    expect(lines[1].length).toBeGreaterThan(1)
  })
  it('uses official 12px status glyph colours only on the icon', () => {
    expect(card(item({ state: 'failed' }), [])).toContain('data-status="failed"')
    expect(card(item({ state: 'failed' }), [])).toContain('已失败')
    expect(card(item({ state: 'failed' }), [])).not.toContain('受阻')
    expect(card(item({ state: 'waiting' }), [gate('review')])).toContain('data-status="review"')
    expect(card(item({ state: 'done' }), [])).toContain('data-status="done"')
  })
})

describe('official confirmation sheet', () => {
  const sheet = (action: CardAction) => renderToStaticMarkup(createElement(CardSheet, {
    item: item({ state: 'waiting', priority: 0 }), gate: gate('approval'), actions: cardActions(item({ state: 'waiting' }), [gate('approval')]).filter((a) => a.kind === 'command'),
    initial: action, connected: true, onRun: () => undefined, onClose: () => undefined,
  }))
  it('has the official title, one close, two balanced lines, an input capsule and a primary CTA', () => {
    const html = sheet(cardActions(item({ state: 'waiting' }), [gate('approval')])[0])
    expect(html).toContain('class="card-sheet"')
    expect(html).toContain('确认批准')
    expect((html.match(/card-sheet__close/g) ?? []).length).toBe(1)
    expect((html.match(/card-sheet__line/g) ?? []).length).toBe(2)
    expect(html).toContain('补充说明…')
    expect(html).toContain('card-action--primary')
    expect(html).not.toContain('取消</button>')
  })
  it('covers approval / reject / accept / rework / answer titles and local supplemental sheets', () => {
    const kinds = ['gate:approve', 'gate:reject', 'gate:accept', 'sheet:detail', 'sheet:supplement', 'gate:rework', 'gate:answer']
    for (const id of kinds.filter((id) => id.startsWith('gate:'))) expect(sheetTitle({ id, kind: 'command', label: '', tone: 'default' })).toMatch(/^确认/)
    expect(sheet(cardActions(item({ state: 'working' }), [])[0])).toContain('发送补充')
  })
  it('uses danger ink only on the CTA, never on the title', () => {
    const html = sheet(cardActions(item({ state: 'waiting' }), [gate('approval')])[1])
    expect(html).toContain('data-sheet-kind="gate:reject"')
    expect(html).toContain('card-action--danger')
    expect(html).toContain('card-sheet__title')
  })
  it('prefers the action input placeholder over the default wording', () => {
    const answer = cardActions(item({ state: 'waiting' }), [gate('clarify')])[0]
    expect(sheet(answer)).toContain('placeholder="回答这个问题…"')
    expect(sheet(answer)).not.toContain('placeholder="补充说明…"')
  })
  it('disables the CTA offline but keeps the supplemental input editable', () => {
    const html = renderToStaticMarkup(createElement(CardSheet, {
      item: item(), gate: undefined, actions: [], initial: cardActions(item({ state: 'working' }), [])[0],
      connected: false, onRun: () => undefined, onClose: () => undefined,
    }))
    expect(html).toContain('card-sheet__cta')
    expect(html).toContain('disabled=""')
    expect(html).not.toContain('<input disabled=""')
  })
})

describe('official bottom composer', () => {
  const render = (props: Partial<typeof noopComposer> = {}) => renderToStaticMarkup(createElement(MissionComposer, { ...noopComposer, ...props }))
  it('is one capsule with the [+][主脑][工作机] toolbar and a round send button', () => {
    const html = render()
    expect(html).toContain('mission-composer__toolbar')
    expect(html).toContain('主脑')
    expect(html).toContain('工作机')
    expect(html).toContain('mission-composer__submit')
    expect(html).not.toContain('停止')
    expect(html).not.toContain('mission-composer__stop')
    expect(html).toContain('mission-composer__status')
    expect(html).toContain('下发指令，@ 引用任务，/ 快捷操作…')
  })
  it('has no product-word labels and lets both model pickers select', () => {
    const html = render({ preferences: { 'model.available.a': '模型甲', 'model.main': '模型甲' } })
    for (const word of ['Cursor', 'Codex', 'OpenAI', 'Multica']) expect(html).not.toContain(word)
    const picker = renderToStaticMarkup(createElement(MissionComposer, {
      ...noopComposer, preferences: { 'model.available.a': '模型甲' },
    }))
    expect(picker).toContain('aria-expanded="false"')
  })
  it('silently disables send and changes the placeholder when offline', () => {
    const html = render({ connected: false })
    expect(html).toContain('控制面未连接，暂不可发送')
    expect(html).toContain('disabled=""')
    expect(html).toContain('mission-composer__submit" aria-label="发送" disabled=""')
    // Offline drafting stays allowed: the textarea keeps its normal placeholder attribute.
    expect(html).not.toContain('textarea disabled=""')
  })
  it('still queues a send while another turn is active and never adds a stop button', () => {
    const html = render({ activeTurnId: 't1', activeTurnStatus: 'processing', seedText: '继续' })
    expect(html).toContain('运行中·下一条指令将排队')
    expect(html).not.toContain('mission-composer__submit" aria-label="发送" disabled=""')
    expect(html).not.toContain('>停止</button>')
  })
})

describe('composer status line priority', () => {
  const receipt = (status: MessageReceiptDto['status'], turnId = 't1'): MessageReceiptDto => ({ message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: turnId, status, duplicate: false })
  const base: ComposerStatusArgs = {
    connected: true, sending: false, error: null, hint: null, hasFailedAttachment: false,
    activeTurnId: null, activeTurnStatus: null, dispatchedTurnId: null, receipt: null,
  }
  const line = (overrides: Partial<ComposerStatusArgs>) => composerStatusLine({ ...base, ...overrides })

  it('follows the strict priority order of the official wording', () => {
    expect(line({ sending: true, activeTurnId: 't1', activeTurnStatus: 'processing', receipt: receipt('done') })).toBe('发送中…')
    expect(line({ error: '发送失败，原提交已保留，可用同一身份重试。', hint: '↑↓ 翻历史指令 · Esc 还原草稿', connected: false })).toBe('发送失败，原提交已保留，可用同一身份重试。')
    expect(line({ hint: '↑↓ 翻历史指令 · Esc 还原草稿', connected: false })).toBe('↑↓ 翻历史指令 · Esc 还原草稿')
    expect(line({ connected: false, activeTurnId: 't1', receipt: receipt('done') })).toBe('控制面未连接，暂不可发送')
    expect(line({ hasFailedAttachment: true, activeTurnId: 't1', activeTurnStatus: 'processing', receipt: receipt('done', 't1') })).toBe('有附件上传失败，可点重试')
    expect(line({ activeTurnId: 't1', activeTurnStatus: 'processing', receipt: receipt('done', 't1') })).toBe('运行中·下一条指令将排队')
    expect(line({ activeTurnId: 't1', activeTurnStatus: 'processing', receipt: receipt('done', 'other') })).toBe('已直答')
    expect(line({ activeTurnId: 't2', activeTurnStatus: 'processing', receipt: receipt('done', 't1') })).toBe('已直答')
    expect(line({ activeTurnId: 't2', receipt: receipt('done', 't1') })).toBe('已直答')
    for (const [status, expected] of [['aborted', '已中止'], ['failed', '处理失败'], ['done', '已直答']] as const) {
      expect(line({ activeTurnId: 't2', activeTurnStatus: 'pending', receipt: receipt(status, 't1') })).toBe(expected)
    }
    expect(line({ activeTurnId: 't1' })).toBe('运行中·下一条指令将排队')
    expect(line({})).toBe('')
  })

  it('keeps receipt-specific wording ahead of the generic queued line and dispatched wording scoped to the receipt', () => {
    expect(line({ activeTurnId: 't1', activeTurnStatus: 'processing', receipt: receipt('pending', 't1') })).toBe('运行中·下一条指令将排队')
    expect(line({ activeTurnId: 't2', activeTurnStatus: 'pending', receipt: receipt('processing', 't1'), dispatchedTurnId: 't1' })).toBe('已派单')
    // The dispatched-turn wording only applies to the receipt for this turn, never on its own.
    expect(line({ activeTurnId: 't2', dispatchedTurnId: 't3' })).toBe('运行中·下一条指令将排队')
    expect(line({ dispatchedTurnId: 't2' })).toBe('')
    expect(line({ dispatchedTurnId: 't2', receipt: receipt('processing', 't2') })).toBe('已派单')
    expect(line({ dispatchedTurnId: 't3', receipt: receipt('pending', 't2') })).toBe('已排队·将在当前任务内发送')
  })

  it('parenthesizes the pending semantics: a pending receipt OR a matching pending active turn', () => {
    expect(line({ activeTurnId: 't1', activeTurnStatus: 'pending', receipt: receipt('processing', 't1') })).toBe('已排队·将在当前任务内发送')
    expect(line({ activeTurnId: 't2', activeTurnStatus: 'processing', receipt: receipt('pending', 't1') })).toBe('已排队·将在当前任务内发送')
    expect(line({ activeTurnId: 't2', activeTurnStatus: 'pending', receipt: receipt('done', 't1') })).toBe('已直答')
  })

  it('disconnected wins over an active turn and running-specific wording', () => {
    expect(line({ connected: false, activeTurnId: 't1', activeTurnStatus: 'processing', receipt: receipt('done', 't1'), dispatchedTurnId: 't1' })).toBe('控制面未连接，暂不可发送')
  })
})

describe('keyboard intents', () => {
  const key = (overrides: Partial<Parameters<typeof composerEnterIntent>[0]> = {}) => ({ key: 'Enter', shiftKey: false, ctrlKey: false, metaKey: false, repeat: false, ...overrides })
  it('sends on plain desktop Enter and on Ctrl/Cmd+Enter for coarse pointers', () => {
    expect(composerEnterIntent(key(), false)).toEqual({ prevent: true, submit: true })
    expect(composerEnterIntent(key({ ctrlKey: true }), true)).toEqual({ prevent: true, submit: true })
    expect(composerEnterIntent(key({ metaKey: true }), true)).toEqual({ prevent: true, submit: true })
    expect(composerEnterIntent(key(), true)).toEqual({ prevent: false, submit: false })
    expect(composerEnterIntent(key({ ctrlKey: true }), false)).toEqual({ prevent: false, submit: false })
    expect(composerEnterIntent(key({ metaKey: true }), false)).toEqual({ prevent: false, submit: false })
    expect(composerEnterIntent(key({ repeat: true }), false)).toEqual({ prevent: true, submit: false })
    expect(composerEnterIntent(key({ repeat: true, ctrlKey: true }), true)).toEqual({ prevent: true, submit: false })
    expect(composerEnterIntent(key({ shiftKey: true }), false)).toEqual({ prevent: false, submit: false })
    expect(composerEnterIntent(key({ shiftKey: true, ctrlKey: true }), true)).toEqual({ prevent: false, submit: false })
    expect(composerEnterIntent(key({ key: 'Escape' }), false)).toEqual({ prevent: false, submit: false })
  })
  it('guards IME, repeats and offline Enter while keeping Escape close', () => {
    const state = { key: 'Enter', repeat: false, isComposing: false, composing: false, keyCode: 0 }
    const intent = (overrides: Partial<typeof state>, connected = true) => sheetKeyIntent({ ...state, ...overrides }, connected)
    expect(intent({})).toEqual({ prevent: true, submit: true, close: false })
    expect(intent({ isComposing: true })).toEqual({ prevent: false, submit: false, close: false })
    expect(intent({ composing: true })).toEqual({ prevent: false, submit: false, close: false })
    expect(intent({ keyCode: 229 })).toEqual({ prevent: false, submit: false, close: false })
    expect(intent({ repeat: true })).toEqual({ prevent: true, submit: false, close: false })
    expect(intent({}, false)).toEqual({ prevent: true, submit: false, close: false })
    expect(intent({ key: 'Escape' })).toEqual({ prevent: true, submit: false, close: true })
    expect(intent({ key: 'a' })).toEqual({ prevent: false, submit: false, close: false })
  })
})

describe('attachment interaction wording', () => {
  const attachment = (state: ComposerAttachment['state']): ComposerAttachment => ({ key: 'a', state, file: { name: 'a.txt', size: 12 } as File })
  const html = (state: ComposerAttachment['state']) => renderToStaticMarkup(createElement(ComposerContext, {
    target: null, attachments: [attachment(state)], onRemoveTarget: () => undefined, onRemove: () => undefined,
    onRetry: () => undefined, onPreview: () => undefined, previewUrl: () => '',
  }))
  it('offers a retry button for failed uploads and keeps filename click semantics aligned', () => {
    const failed = html('failed')
    expect(failed).toContain('重试</button>')
    expect(failed).toContain('上传失败')
    expect(failed).toContain('mission-composer__file')
    expect((failed.match(/disabled=""/g) ?? [])).toHaveLength(0)
    expect(html('uploading')).toContain('disabled=""')
  })
  it('announces the retry wording rather than a click on the filename', () => {
    expect(composerStatusLine({
      connected: true, sending: false, error: null, hint: null, hasFailedAttachment: true,
      activeTurnId: 't1', activeTurnStatus: 'processing', dispatchedTurnId: null, receipt: null,
    })).toBe('有附件上传失败，可点重试')
  })
})

describe('wall rendering', () => {
  it('caps the 已完成 group inside the archive fold at 20 cards and says how many are hidden', () => {
    const many = Array.from({ length: 31 }, (_, index) => item({ id: `tsk_${index}`, updated_at: `2026-12-05T00:${String(index).padStart(2, '0')}:00Z` }))
    const html = renderToStaticMarkup(createElement(BoardArchiveFold, {
      history: { completed: many, archived: [], count: many.length }, open: true, onToggle: () => undefined, gates: [], connected: true, onOpenDetail: () => undefined,
    }))
    expect((html.match(/data-mission-card-id=/g) ?? []).length).toBe(20)
    expect(html).toContain('还有 11 条已完成任务')
  })
  it('separates local drafts from four kernel groups in four tracks and preserves the offline banner', () => {
    const view = { ...INITIAL_STATE, connected: true, items: [item(), item({ id: 'previous', state: 'cancelled' })], gates: [gate('clarify', null)] }
    const html = renderToStaticMarkup(createElement(MissionControlStage, { view, dispatch: {} as never, theme: 'light-frost' }))
    expect(html).not.toContain('data-clarify-gate')
    expect(html).not.toContain('mission-clarify')
    expect(html).not.toContain('等待回答')
    const tracks = [...html.matchAll(/data-mission-column-id="([^"]+)"/g)].map(match => match[1])
    const groups = [...html.matchAll(/data-mission-section="([^"]+)"/g)].map(match => match[1])
    expect(tracks).toEqual(['todo', 'running', 'attention', 'completed'])
    expect(groups).toEqual(['todo', 'running', 'attention', 'completed', 'archived'])
    expect(html).toContain('data-board-action="create-todo"')
    expect(html).toContain('data-board-group="archived"')
    const offline = renderToStaticMarkup(createElement(MissionControlStage, { view: { ...view, connected: false, initialSnapshot: undefined }, dispatch: {} as never, theme: 'light-frost' }))
    expect(offline).toContain('data-mission-offline')
    expect(offline).toContain('data-mission-section="archived"')
    expect(offline).toContain('<strong>控制面未连接</strong> — 暂不可发送或派发任务')
    expect(offline).toContain('data-mission-board="true"')
  })
})

describe('terminal outcomes are not done', () => {
  it('puts cancelled and failed tasks in their own bucket', () => {
    const proj = buildMissionProjection([item({ id: 'a', state: 'done' }), item({ id: 'b', state: 'cancelled' }), item({ id: 'c', state: 'failed' })], 'all', '')
    expect(proj.counts).toEqual({ all: 3, attention: 0, running: 0, completed: 1, archived: 2 })
    expect(classifyBucket(item({ state: 'failed' }))).toBe('archived')
  })
})

describe('topbar', () => {
  const base = {
    connected: true, paused: false, onlineWorkers: 2, workerTotal: 3, plugins: [], filter: 'all' as const,
    counts: { all: 5, attention: 1, running: 2, completed: 1, archived: 1 }, searchQuery: '', notesOpen: false, notesText: '', theme: 'light-frost' as const,
    onSelectFilter: () => undefined, onSearchChange: () => undefined, onToggleNotes: () => undefined, onNotesTextChange: () => undefined,
    onSendNotesToComposer: () => undefined, onTogglePause: () => undefined, onToggleTheme: () => undefined, onOpenWorkbench: () => undefined,
    onOpenSettings: () => undefined, onBrandClick: () => undefined,
  }
  it('keeps the offline label and five filter pills', () => {
    expect(renderToStaticMarkup(createElement(ConsoleTopbar, base))).toContain('在线 · 2 worker')
    expect(renderToStaticMarkup(createElement(ConsoleTopbar, { ...base, connected: false }))).toContain('离线 · 无真实数据')
  })
  it('counts only workers usable and seen in the last 10 minutes', () => {
    const now = Date.parse('2026-12-05T00:00:00Z')
    const worker = (lastSeen: string | null, extra: Partial<{ paused: boolean; revoked: boolean }> = {}) => ({ id: 'w', name: 'w', labels: {}, capacity: 1, revoked: false, paused: false, last_seen_at: lastSeen, ...extra })
    expect(activeWorkerCount([worker('2026-12-04T23:55:00Z'), worker('2026-12-04T23:40:00Z'), worker('2026-12-04T23:58:00Z', { paused: true }), worker(null)], now)).toBe(1)
  })
})
