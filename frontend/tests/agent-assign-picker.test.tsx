import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { AgentAssignPicker } from '../src/features/mission/AgentAssignPicker'
import { OrcaMessageRow } from '../src/features/mission/OrcaMessageRow'
import { ChatTurnNav } from '../src/ui/ChatTurnNav'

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
})
