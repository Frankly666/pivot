/** spec-lib-25-kanban Designer FAIL rework · blocking items 1–6 + soft follow-ups. */
import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import type { WorkItemDto } from '../src/contracts/api'
import { MissionCard, twoLines } from '../src/features/mission/MissionCard'
import { CardSheet } from '../src/features/mission/CardSheet'
import { BoardArchiveFold } from '../src/features/mission/MissionBoardColumn'
import { MissionTaskModal } from '../src/features/mission/MissionTaskModal'
import { cardActions } from '../src/features/mission/cardActions'
import { statusOf, statusWord } from '../src/ui/StatusIcon'
import { classifyBucket, isBlocked } from '../src/lib/missionCounts'
import { buildMissionProjection } from '../src/features/mission/missionProjection'
import { columnLayoutTransition, UI_EASE_OUT } from '../src/features/mission/boardMotion'
import { isToolEventRunning } from '../src/features/mission/TaskTimeline'
import { KernelTransport } from '../src/lib/transport'

const missionCss = readFileSync(new URL('../src/styles/mission.css', import.meta.url), 'utf8')
const modalSource = readFileSync(new URL('../src/features/mission/MissionTaskModal.tsx', import.meta.url), 'utf8')
const cardSource = readFileSync(new URL('../src/features/mission/MissionCard.tsx', import.meta.url), 'utf8')
const sheetSource = readFileSync(new URL('../src/features/mission/CardSheet.tsx', import.meta.url), 'utf8')
const stageSource = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')
const columnSource = readFileSync(new URL('../src/features/mission/MissionBoardColumn.tsx', import.meta.url), 'utf8')
const topbarSource = readFileSync(new URL('../src/ui/ConsoleTopbar.tsx', import.meta.url), 'utf8')
const settingsSource = readFileSync(new URL('../src/features/settings/SettingsModal.tsx', import.meta.url), 'utf8')

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'done', plugin: 'x', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '', updated_at: '', ...overrides,
  }
}
const modal = (it: WorkItemDto, connected = true) => renderToStaticMarkup(createElement(MissionTaskModal, {
  item: it, connected, onClose: () => undefined, onContinue: async () => ({ message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: 't', status: 'pending' as const, duplicate: false }),
  transport: new KernelTransport('/api/v1'), tasks: [], preferences: {}, activeTurnId: null, activeTurnStatus: null,
  dispatchedTurnId: null, onConfigureModel: () => undefined,
}))
const card = (it: WorkItemDto) => renderToStaticMarkup(createElement(MissionCard, {
  item: it, gates: [], connected: true, onOpenDetail: () => undefined,
}))
const noopColumn = { gates: [], connected: true, onOpenDetail: () => undefined } as const

describe('B1 · one task shell with the same-family composer for every state', () => {
  it('renders + / 主脑 / 工作机 / Send and no read-only footer even when failed, cancelled, working or queued', () => {
    for (const state of ['queued', 'working', 'waiting', 'done', 'failed', 'cancelled'] as const) {
      const html = modal(item({ state }))
      // SA-44 rework: ONE Multica comment-composer (attach + send) replaces
      // the Pivot kernel dock composer on both right surfaces.
      expect(html).toContain('data-mc="comment-composer"')
      expect(html).toContain('aria-label="添加附件"')
      expect(html).toContain('aria-label="发送"')
      expect(html).toContain('留下评论')
      expect(html).not.toContain('mission-modal-foot')
      expect(html).not.toContain('>关闭</button>')
      expect(html).not.toContain('Stop')
    }
    expect(modalSource).not.toContain('canContinue')
  })
  it('sends the composer through onContinue with the open task as its locked target', () => {
    void modal(item({ state: 'failed' }))
    expect(modalSource).toContain('task_ref: item.id')
    expect(modalSource).toContain('onContinue')
    expect(modalSource).toContain('onSubmit={feedSubmit}')
  })
  it('SA-38: card click opens the peek; entry wording / gate confirmations live in the peek', () => {
    const html = card(item({ state: 'done' }))
    expect(cardSource).toContain('onOpenDetail(item)')
    expect(cardSource).not.toContain('capsuleAction')
    expect(html).not.toContain('查看详情…')
    expect(html).not.toContain('card-action')
    expect(cardActions(item({ state: 'done' }), [])[0].id).toBe('sheet:detail')
    expect(card(item({ state: 'failed' }))).not.toContain('补充说明…')
    // CardSheet is now a peek-internal drawer over the same kernel confirmation component.
    expect(modalSource).toContain('<CardSheet')
    expect(modalSource).toContain('data-peek-card-sheet')
    expect(missionCss).toContain(".card__host[data-sheet-open='true'] { height: 240px; }")
  })
  it('does not present the bottom dock as a second task chat home', () => {
    // SA-33 tighten: left 「工作」rail is dispatch-only; the global turn log no longer renders there.
    expect(stageSource).not.toContain('data-left-dispatch')
    expect(stageSource).toContain('OrcaChatHost')
    expect(stageSource).not.toContain('<Turnbar')
    expect(stageSource).not.toContain('展开对话')
  })
})

describe('B2 · 受阻 only for isBlocked; failed is a terminal outcome', () => {
  it('maps failed → failed/已失败 and keeps it in the board archive fold·已归档', () => {
    const failed = item({ state: 'failed', blocker: '额度不足' })
    expect(statusOf(failed)).toBe('failed')
    expect(statusWord('failed')).toBe('已失败')
    expect(classifyBucket(failed)).toBe('archived')
    const html = card(failed)
    expect(html).toContain('data-status="failed"')
    expect(html).toContain('已失败')
    expect(html).not.toContain('>受阻<')
    expect(buildMissionProjection([failed]).history.archived.map((i) => i.id)).toEqual(['tsk_1'])
  })
  it('keeps a non-terminal blocker labelled 受阻 and moves it to 待你处理', () => {
    const blocked = item({ state: 'working', blocker: '缺预发凭证' })
    expect(isBlocked(blocked)).toBe(true)
    expect(statusOf(blocked)).toBe('blocked')
    expect(classifyBucket(blocked)).toBe('attention')
    expect(card(blocked)).toContain('受阻')
  })
})

describe('B3 · board fold always has the 已完成 group structure (when open)', () => {
  const ended = buildMissionProjection([item({ state: 'failed' })]).history
  it('shows the group label and a quiet empty state when there is no completed task', () => {
    const html = renderToStaticMarkup(createElement(BoardArchiveFold, { history: ended, open: true, onToggle: () => undefined, ...noopColumn }))
    expect(html).toContain('data-mission-completed-group')
    expect(html).toContain('已完成')
    expect(html).toContain('data-mission-completed-empty')
    expect(html).toContain('暂无已完成')
    expect(html).toContain('data-mission-archive-fold')
    // The fold is titled 已完成 and counts 已完成 only; the archived card is in its column, not here.
    expect(html).toContain('已完成 0')
    expect(html).not.toContain('已归档')
    expect(html).not.toContain('data-mission-archived-group')
    expect(html).not.toContain('data-mission-card-id')
    expect(columnSource).not.toContain('ended && visible.length > 0')
  })
  it('keeps the label with real completed cards and does not duplicate the empty hint', () => {
    const withDone = buildMissionProjection([item({ id: 'done', state: 'done' }), item({ id: 'failed', state: 'failed' })]).history
    const html = renderToStaticMarkup(createElement(BoardArchiveFold, { history: withDone, open: true, onToggle: () => undefined, ...noopColumn }))
    expect(html).toContain('data-mission-completed-group')
    expect(html).not.toContain('data-mission-completed-empty')
    expect(html).toContain('data-mission-card-id="done"')
    expect(html).not.toContain('data-mission-card-id="failed"')
  })
})

describe('B4 · long columns scroll inside their own viewport', () => {
  it('reserves natural height for every stack, including approvals, archive and local drafts', () => {
    const workflowCss = readFileSync(new URL('../src/features/mission/boardWorkflow.css', import.meta.url), 'utf8')
    expect(stageSource).toContain("import './boardWorkflow.css'")
    expect(workflowCss).toMatch(/\.pivot-workspace \.board \.col__scroll > \* \{[^}]*flex: 0 0 auto/)
    expect(columnSource).toContain('data-board-group="other"')
    expect(columnSource).toContain('data-board-group="archived"')
  })

  it('wraps the stack in a scrollable region that fills the fluid column above the dock', () => {
    expect(columnSource).toContain('className="col__scroll"')
    expect(missionCss).toMatch(/\.col__scroll \{[^}]*overflow-y: auto/)
    expect(missionCss).toMatch(/\.col__scroll \{[^}]*flex: 1 1 auto/)
    expect(missionCss).toMatch(/\.col__scroll \{[^}]*max-height: none/)
    expect(missionCss).toContain('--pivot-board-side-inset')
    expect(missionCss).toMatch(/\.scroll \{[^}]*overflow: hidden/)
    expect(missionCss).toMatch(/\.wall \{[^}]*height: 100%/)
    expect(missionCss).toMatch(/\.wall \{[^}]*min-height: 0/)
    expect(missionCss).toMatch(/\.col__head \{[^}]*flex: 0 1 auto/)
  })
})

describe('B5 · no mid-word Latin breaks and no CJK single-character wraps', () => {
  const LATIN = /[A-Za-z][A-Za-z0-9_-]*/
  it('splits only at whitespace, punctuation or CJK character edges', () => {
    const cases = [
      'API Error: Request rejected (429) · WorkBuddy: 当前无可用Token额度',
      'Not logged in · Please run /login',
      'WorkBuddy token exhausted please retry later with another model',
      'Worker 领取了任务租约，等待工作机开始执行',
      '将授权工人向 staging 推送鉴权中间件修复，批准后不可自动撤回。',
    ]
    for (const text of cases) {
      const lines = twoLines(text)
      expect(lines.join('').replace(/\s/g, '')).toBe(lines.length > 1 ? text.replace(/\s+/g, ' ').trim().replace(/\s/g, '') : text.replace(/\s+/g, ' ').trim().replace(/\s/g, ''))
      for (const line of lines) {
        // A Latin word from the input is never cut across the two lines.
        for (const word of text.match(LATIN) ?? []) {
          if (!lines.join(' ').includes(word)) throw new Error(`lost Latin word ${word}`)
        }
        expect(line).not.toMatch(/^[A-Za-z]+[A-Za-z]*\/[A-Za-z]/)
      }
    }
    const mid = twoLines('API Error: Request rejected (429) · WorkBuddy: 当前无可用Token额度')
    expect(mid[0]).not.toContain('WorkB')
    expect(mid[1]).not.toMatch(/^uddy/)
  })
  it('uses break-word / normal word-break / strict line-break on card and sheet copy', () => {
    for (const selector of ['.card__line', '.card-sheet__line', '.card-sheet__title']) {
      expect(missionCss).toMatch(new RegExp(selector.replace('.', '\\.') + ' \\{[^}]*overflow-wrap: break-word'))
      expect(missionCss).toMatch(new RegExp(selector.replace('.', '\\.') + ' \\{[^}]*word-break: normal'))
      expect(missionCss).toMatch(new RegExp(selector.replace('.', '\\.') + ' \\{[^}]*line-break: strict'))
    }
    expect(missionCss).not.toMatch(/\.card__line \{[^}]*overflow-wrap: anywhere/)
    expect(sheetSource).toContain('只按空白/标点/CJK 字边界切，不切拉丁词')
    const sheet = renderToStaticMarkup(createElement(CardSheet, {
      item: item(), gate: undefined, actions: cardActions(item(), []),
      initial: cardActions(item(), [])[0], connected: true, onRun: () => undefined, onClose: () => undefined,
    }))
    expect(sheet).toContain('查看详情')
    expect(sheet).not.toContain('待</h4>')
  })
})

describe('B6 · true column FLIP and stable card identity', () => {
  it('enables Motion layout on col-wrap with the shared 240ms ease rhythm', () => {
    expect(stageSource).toContain("layout={reduce ? false : 'position'}")
    expect(stageSource).toContain('transition={reduce ? { duration: 0 } : columnLayoutTransition}')
    // SA-33: column reorder settles with the copied drop timing (170ms, UI_EASE_OUT).
    expect(columnLayoutTransition.layout).toEqual({ duration: 0.17, ease: UI_EASE_OUT })
    expect(columnLayoutTransition.x).toEqual({ duration: 0 })
    expect(UI_EASE_OUT).toEqual([0.23, 1, 0.32, 1])
  })
  it('measures drop midlines from transform-free layout offsets, not the ghost rect', () => {
    const columns = readFileSync(new URL('../src/features/mission/useBoardColumns.ts', import.meta.url), 'utf8')
    expect(stageSource).toContain('useBoardColumns(visibleSections, boardRef, !!isCompact)')
    expect(columns).toContain('node.offsetTop + node.offsetHeight / 2')
    expect(columns).toContain('node.offsetLeft + node.offsetWidth / 2')
    expect(columns).not.toContain('box.left + box.width / 2')
  })
  it('moves one inert paint layer only after a committed change and never opens the scrollports', () => {
    const flight = readFileSync(new URL('../src/features/mission/BoardTransitions.tsx', import.meta.url), 'utf8')
    expect(stageSource).toContain('LayoutGroup id="mission-board"')
    expect(stageSource).toContain('view.snapshotRevision')
    expect(columnSource).not.toContain('popLayout')
    expect(flight).toContain('getSnapshotBeforeUpdate')
    expect(flight).toContain('prefers-reduced-motion: reduce')
    expect(flight).toContain('ghost.inert = true')
    expect(flight).toContain('UI_MOTION_DURATION.standard * 1000')
    expect(missionCss).not.toContain('data-card-layout-flying')
  })
})

describe('soft follow-ups', () => {
  it('drops the 进行中 live badge on finished tool cards', () => {
    expect(isToolEventRunning({ id: 'e', kind: 'job_leased', summary: '领取', actor: 'wrk_1', occurred_at: '' })).toBe(false)
  })
  it('uses neutral pulse readouts and the 外观 shell title', () => {
    expect(topbarSource).toContain('等待决定')
    expect(topbarSource).not.toContain("label: '待拍板'")
    expect(settingsSource).toContain("ordered.find((p) => p.id === initialPane)")
  })
})
