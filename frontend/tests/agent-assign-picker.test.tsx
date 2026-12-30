import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { AgentAssignPicker } from '../src/features/mission/AgentAssignPicker'
import { OrcaMessageRow } from '../src/features/mission/OrcaMessageRow'
import { OrcaChatView } from '../src/features/mission/OrcaChatTranscript'
import { TurnActivityLine } from '../src/features/mission/TurnActivityLine'
import { TurnStatusState } from '../src/lib/turnStatus'
import { INITIAL_STATE, reduceConsoleState } from '../src/lib/store'
import { RailActions } from '../src/registry/RailActions'
import { ChatTurnNav } from '../src/ui/ChatTurnNav'
import { DailyModePicker } from '../src/plugins/daily/DailyModePicker'
import { DailyStarterChips } from '../src/plugins/daily/DailyConfigCards'

describe('AgentAssignPicker & dialogue craft', () => {
  it('renders auto label when empty and selected agent label when assigned', () => {
    const autoHtml = renderToStaticMarkup(
      <AgentAssignPicker value="" readyAgents={['claude-code', 'codex']} onChange={vi.fn()} />,
    )
    expect(autoHtml).toContain('data-agent-assign-trigger')
    expect(autoHtml).toContain('自动')

    const codexHtml = renderToStaticMarkup(
      <AgentAssignPicker value="codex" readyAgents={['claude-code', 'codex']} onChange={vi.fn()} />,
    )
    expect(codexHtml).toContain('Codex')
    expect(codexHtml).toContain('指派 Agent：Codex')
  })

  it('renders ChatTurnNav dots, quiet assistant action bar, and keeps files red-line clean', () => {
    const navHtml = renderToStaticMarkup(
      <ChatTurnNav
        turns={[
          { id: 'u1', question: '第一问', preview: '第一答', timeLabel: '12:00' },
          { id: 'u2', question: '第二问', preview: '第二答', timeLabel: '12:01' },
        ]}
        scrollRef={{ current: null }}
        itemSelector={(id) => `[data-id="${id}"]`}
        variant="stage"
        dataAttr="chat"
      />,
    )
    expect(navHtml).toContain('data-chat-turn-nav=""')
    expect(navHtml).toContain('chat-turn-nav--stage')

    const rowHtml = renderToStaticMarkup(
      <OrcaMessageRow
        message={{ id: 'a1', role: 'assistant', text: '回答内容', timestamp: 1, turnId: 't1', tools: [] }}
        workedSeconds={4}
        onRegenerate={vi.fn()}
      />,
    )
    expect(rowHtml).toContain('aria-label="复制回答"')
    expect(rowHtml).toContain('重新生成')
    expect(rowHtml).toContain('已工作 4 秒')

    const pickerSrc = readFileSync(resolve(__dirname, '../src/features/mission/AgentAssignPicker.tsx'), 'utf-8')
    const navSrc = readFileSync(resolve(__dirname, '../src/ui/ChatTurnNav.tsx'), 'utf-8')
    const transcriptSrc = readFileSync(resolve(__dirname, '../src/features/mission/OrcaChatTranscript.tsx'), 'utf-8')
    const vendoredCss = readFileSync(resolve(__dirname, '../src/styles/orca-native-chat.chat.css'), 'utf-8')
    const workerModelSrc = readFileSync(resolve(__dirname, '../src/features/mission/WorkerModel.tsx'), 'utf-8')

    expect(pickerSrc.split('\n').length).toBeLessThanOrEqual(300)
    expect(navSrc.split('\n').length).toBeLessThanOrEqual(300)
    expect(pickerSrc).not.toMatch(/Sparkles|✦|backdrop-filter|backdrop-blur|#[0-9a-fA-F]{3,8}|rgba?\(/)
    expect(navSrc).not.toMatch(/Sparkles|✦|backdrop-filter|backdrop-blur|#[0-9a-fA-F]{3,8}|rgba?\(/)
    expect(transcriptSrc).not.toContain('backdrop-blur')
    expect(vendoredCss).not.toMatch(/\.backdrop-blur-md\s*\{/)
    expect(workerModelSrc).toContain('fallbackCpu')
    expect(workerModelSrc).not.toContain('fallbackSuperAgent')
  })

  it('renders a single borderless live loader without 0s jitter and keeps CSS free of legacy :has() pills', () => {
    const now = Date.now()
    const ts = new TurnStatusState()
    ts.receive({
      turn_id: 'trn_1',
      phase: 'tool_running',
      label: '正在分析依赖…',
      steps: [
        { id: 's_done', tool: 'read', kind: 'read', label: '已读取配置', status: 'done', duration_ms: 120 },
        { id: 's_run', tool: 'search', kind: 'search', label: '正在搜索引用', status: 'running' },
      ],
    })
    const liveHtml = renderToStaticMarkup(<TurnActivityLine status={ts.view.get('trn_1')} fallbackStartedAt={now} />)
    expect(liveHtml).not.toContain('turn-activity__timer')
    expect(liveHtml).not.toContain('>0s<')
    expect(liveHtml.indexOf('已读取配置')).toBeLessThan(liveHtml.indexOf('turn-activity__head'))

    const chatHtml = renderToStaticMarkup(
      <OrcaChatView
        title="全局"
        memoryKey="qa_single_loader"
        working
        turnStatus={ts.view}
        timings={[{ turnId: 'trn_1', startedAt: now, workedSeconds: null, status: 'processing' }]}
        messages={[
          { id: 'u1', role: 'user', text: '测试单加载态', timestamp: now, turnId: 'trn_1', delivery: 'processing', tools: [] },
        ]}
        onSend={vi.fn(async () => {})}
      />,
    )
    expect((chatHtml.match(/data-curve-loader=""/g) ?? []).length).toBe(1)
    expect(chatHtml).not.toContain('orca-live-thinking')

    const workerCss = readFileSync(resolve(__dirname, '../src/features/mission/WorkerFacts.css'), 'utf-8')
    const transcriptCss = readFileSync(resolve(__dirname, '../src/features/mission/orcaTranscript.css'), 'utf-8')
    expect(workerCss).toContain('.turn-activity[data-live] .turn-activity__head')
    expect(workerCss).not.toContain('.turn-activity__head:has(.turn-activity__label[data-live])')
    expect(transcriptCss).not.toContain(':has([data-chat-turn-nav])')
  })

  it('renders refined sidebar chat badge states and preserves paused state on daily_turn runtime events', () => {
    const spaces = [
      { id: 'work', title: '工作', label: '工作', glyph: null, attrs: {}, open: vi.fn() },
      { id: 'chat', title: '对话', label: '对话', glyph: null, attrs: {}, open: vi.fn() },
    ]
    const doneHtml = renderToStaticMarkup(
      <RailActions mobile={false} mainView="board" screens={[]} spaces={spaces} chatIndicator={{ running: false, unread: 1, tone: 'done' }} />,
    )
    expect(doneHtml).toContain('mc-rail__chat-badge')
    expect(doneHtml).toContain('data-state="done"')
    expect(doneHtml).not.toContain('data-pill="true"')

    const pillHtml = renderToStaticMarkup(
      <RailActions mobile={false} mainView="board" screens={[]} spaces={spaces} chatIndicator={{ running: false, unread: 3, tone: 'done' }} />,
    )
    expect(pillHtml).toContain('data-pill="true"')
    expect(pillHtml).toContain('>3<')

    const errHtml = renderToStaticMarkup(
      <RailActions mobile={false} mainView="board" screens={[]} spaces={spaces} chatIndicator={{ running: false, unread: 1, tone: 'error' }} />,
    )
    expect(errHtml).toContain('data-state="error"')

    const runHtml = renderToStaticMarkup(
      <RailActions mobile={false} mainView="board" screens={[]} spaces={spaces} chatIndicator={{ running: true, unread: 0, tone: 'done' }} />,
    )
    expect(runHtml).toContain('data-state="running"')

    const viewingHtml = renderToStaticMarkup(
      <RailActions mobile={false} mainView="daily" screens={[]} spaces={spaces} chatIndicator={{ running: true, unread: 2, tone: 'done' }} />,
    )
    expect(viewingHtml).not.toContain('mc-rail__chat-badge')

    const pausedState = { ...INITIAL_STATE, paused: true }
    const nextState = reduceConsoleState(pausedState, {
      type: 'sse', kind: 'runtime', payload: { daily_turn: { phase: 'end', thread_id: 'thr_1', turn_id: 'trn_1', status: 'done' } },
    })
    expect(nextState.paused).toBe(true)

    const pickerSrc = readFileSync(resolve(__dirname, '../src/plugins/daily/DailyModePicker.tsx'), 'utf-8')
    const cardsSrc = readFileSync(resolve(__dirname, '../src/plugins/daily/DailyConfigCards.tsx'), 'utf-8')
    expect(pickerSrc).not.toContain('LOBE_MARKS')
    expect(cardsSrc).not.toContain('LOBE_MARKS')
    const pickerHtml = renderToStaticMarkup(<DailyModePicker value="codex" onChange={vi.fn()} />)
    expect(pickerHtml).toContain('p2-mode-badge')
    expect(pickerHtml).toContain('data-size="sm"')
    expect(pickerHtml).not.toContain('data-mode-badge=')
    const startersHtml = renderToStaticMarkup(<DailyStarterChips mode="codex" onPick={vi.fn()} />)
    expect(startersHtml.match(/data-size="lg"/g)?.length).toBe(4)
    expect(startersHtml).not.toContain('data-mode-badge=')
  })
})
