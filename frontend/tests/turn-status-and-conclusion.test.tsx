import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { TurnStatusState } from '../src/lib/turnStatus'
import { classifyTaskTranscript } from '../src/features/mission/chatLifecycle'
import { humanizeProcessEvent, TaskProcessDisclosure, TurnActivityLine } from '../src/features/mission/TurnActivityLine'
import { OrcaMessageRow } from '../src/features/mission/OrcaMessageRow'
import type { OrcaChatMessage } from '../src/features/mission/orcaChatMessages'

const ev = (id: string, kind: string, summary: string, at = '2026-12-20T16:19:00Z'): OrcaChatMessage => ({
  id, role: 'assistant', text: summary, timestamp: Date.parse(at), turnId: null, tools: [],
  event: { id, kind, summary, actor: 'wrk_1', occurred_at: at },
})

describe('TurnStatusState and TurnActivityLine', () => {
  it('tracks live tool steps, preserves them on finish, and ignores malformed frames', () => {
    const state = new TurnStatusState()
    expect(state.receive({ turn_id: '', phase: 'connecting', label: 'x' })).toBe(false)
    expect(state.receive({
      turn_id: 'trn_1', task_id: 'tsk_1', phase: 'tool_running', label: '正在搜索历史任务「qqvipbiz」',
      steps: [{ id: 's1', tool: 'lookup', kind: 'search', label: '正在搜索历史任务「qqvipbiz」', status: 'running' }],
    })).toBe(true)
    expect(state.view.getActiveForTask('tsk_1')?.label).toBe('正在搜索历史任务「qqvipbiz」')
    const liveHtml = renderToStaticMarkup(<TurnActivityLine status={state.view.get('trn_1')} />)
    expect(liveHtml).toContain('正在搜索历史任务「qqvipbiz」')
    expect(liveHtml).toContain('data-live="true"')
    state.finish('trn_1')
    expect(state.view.getActiveForTask('tsk_1')).toBeNull()
    const settled = state.view.get('trn_1')
    expect(settled?.phase).toBe('done')
    expect(settled?.steps[0]?.status).toBe('done')
    const settledHtml = renderToStaticMarkup(<TurnActivityLine status={settled} />)
    expect(settledHtml).toContain('已完成 1 项操作')
  })
})

describe('task transcript separation and conclusion presentation', () => {
  it('collapses noisy internal/retry events and promotes the final answer as 交付结论', () => {
    const rows: OrcaChatMessage[] = [
      ev('e_rej', 'event_rejected', '拒绝事件 evt_ee58e647079f4a: empty_or_placeholder_conclusion'),
      ev('e_prog', 'progress', '读取 CollectCardFlipContainer.kt'),
      ev('e_done', 'completed', '# 只读核查报告：qqvipbiz 打卡主页 ## 0. 原始输入 - 线索一'),
      ev('e_cf1', 'coordination_failed', '任务 tsk_8a9fe890da1547 汇总失败，已保留现有记录。将自动重试。'),
      { id: 'm_fail', role: 'assistant', text: '任务 tsk_8a9fe890da1547 汇总失败，已保留现有记录。请在本卡确认后继续，勿重复派单。', timestamp: 10, turnId: 't1', tools: [] },
      ev('e_gate', 'gate_answer', '门禁已处理: answer'),
      { id: 'm_final', role: 'assistant', text: '已完成只读核查并交付完整正文报告。结论：收集卡翻转用的是自研 Direct Flip。', timestamp: 20, turnId: 't2', tools: [] },
    ]
    const res = classifyTaskTranscript(rows, 'done')
    expect([...res.conclusionIds]).toEqual(['m_final'])
    for (const noisy of ['e_rej', 'e_prog', 'e_done', 'e_cf1', 'm_fail', 'e_gate']) {
      expect(res.processIds.has(noisy)).toBe(true)
    }
    expect(humanizeProcessEvent(rows[0]!.event!).text).toBe('回执摘要未提取出有效结论，已自动补交')
    expect(humanizeProcessEvent(ev('e_rej2', 'event_rejected', '拒绝事件 evt_cd71628bc3b142: no_action_without_checks_and_reason').event!).text)
      .toBe('回执校验未通过（缺少可核验结论或含待办/否定措辞）')
    expect(humanizeProcessEvent(rows[0]!.event!).text).not.toContain('evt_')
    expect(humanizeProcessEvent(rows[3]!.event!).text).toContain('汇总遇到波动')
    const groupHtml = renderToStaticMarkup(<TaskProcessDisclosure group={rows.slice(0, 6)} open={false} onToggle={() => undefined} />)
    expect(groupHtml).toContain('执行过程 · 6 条记录')
    expect(groupHtml).toContain('含 2 次重试/校验')
    const conclusionHtml = renderToStaticMarkup(
      <OrcaMessageRow message={rows.at(-1)!} conclusion="delivered" artifactCount={3} onOpenDeliverables={() => undefined} />,
    )
    expect(conclusionHtml).toContain('data-chat-conclusion="delivered"')
    expect(conclusionHtml).toContain('交付结论')
    expect(conclusionHtml).toContain('原始报告 · 3')
  })

  it('keeps real active blocker visible when task is still waiting or failed', () => {
    const rows: OrcaChatMessage[] = [
      ev('e_old', 'coordination_failed', '任务 tsk_1 汇总失败，已保留现有记录。将自动重试。'),
      ev('e_blk', 'blocked', '缺少仓库访问权限'),
    ]
    const res = classifyTaskTranscript(rows, 'waiting')
    expect(res.processIds.has('e_old')).toBe(true)
    expect(res.processIds.has('e_blk')).toBe(false)
  })
})
