import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { OrcaChatView } from '../src/features/mission/OrcaChatTranscript'
import type { OrcaChatMessage } from '../src/features/mission/orcaChatAdapter'
import { createChatDrafts } from '../src/features/mission/chatDrafts'
import { fire, mount } from './interactionHarness'

const message = (id: string, role: OrcaChatMessage['role'], text: string, turnId: string | null = 'turn-1'): OrcaChatMessage => ({
  id, role, text, timestamp: 1, turnId, tools: [],
})

const view = (props: Partial<React.ComponentProps<typeof OrcaChatView>> = {}) => renderToStaticMarkup(
  <OrcaChatView title="测试对话" memoryKey="transcript-regression" onSend={vi.fn(async () => undefined)} {...props}
    messages={props.messages ?? []} />,
)

describe('transcript split regressions', () => {
  it('does not stack the welcome page over existing messages', () => {
    const composer = { drafts: createChatDrafts(), connected: true, scope: 'global', transport: {} as never }
    const html = view({ composer, messages: [message('m-1', 'user', '已有消息')] })
    expect(html).not.toContain('class="pivot-welcome"')
    expect(html).toContain('已有消息')
  })

  it('renders the history window instead of all truncated rows', () => {
    const messages = Array.from({ length: 40 }, (_, index) => message(`m-${index}`, 'user', `历史 ${index}`, `turn-${index}`))
    const html = view({ messages })
    expect(html).not.toContain('历史 0')
    expect(html).toContain('历史 39')
    expect(html).toContain('data-history-earlier="记录"')
  })

  it('toggles a settled Worked for status row', async () => {
    const mounted = await mount(<OrcaChatView title="测试对话" memoryKey="worked" onSend={vi.fn(async () => undefined)}
      messages={[message('u-1', 'user', '问题'), message('r-1', 'reasoning', '思考', 'turn-1'), message('a-1', 'assistant', '回答')]}
      timings={[{ turnId: 'turn-1', startedAt: 1, workedSeconds: 4, status: 'done' }]} />)
    const button = mounted.host.querySelector('[data-native-chat-turn-status="settled"]')!
    expect(button.attributes.get('aria-expanded')).toBe(false)
    await fire(button, 'click')
    expect(button.attributes.get('aria-expanded')).toBe(true)
    mounted.unmount()
  })

  it('shares the notes disclosure store with the transcript surface', async () => {
    const mounted = await mount(<OrcaChatView title="测试对话" memoryKey="notes" foldWorker
      onSend={vi.fn(async () => undefined)} messages={[message('n-1', 'reasoning', '执行思考', null)]} />)
    const button = mounted.host.querySelector('.worker-notes')!
    expect(button.attributes.get('aria-expanded')).toBe(false)
    await fire(button, 'click')
    expect(button.attributes.get('aria-expanded')).toBe(true)
    expect(mounted.host.textContent).toContain('执行思考')
    mounted.unmount()
  })

  it('renders a done task conclusion and invokes the raw report action', async () => {
    const onOpenDeliverables = vi.fn()
    const mounted = await mount(<OrcaChatView title="任务" memoryKey="task" taskId="task-1" taskState="done"
      artifactCount={2} onOpenDeliverables={onOpenDeliverables} onSend={vi.fn(async () => undefined)}
      messages={[message('u-1', 'user', '执行任务'), message('a-1', 'assistant', '已完成任务')]} />)
    expect(mounted.host.querySelector('[data-chat-conclusion="delivered"]')).not.toBeNull()
    const report = mounted.host.querySelector('.pivot-conclusion__files')!
    expect(report.textContent).toContain('原始报告')
    await fire(report, 'click')
    expect(onOpenDeliverables).toHaveBeenCalledTimes(1)
    mounted.unmount()
  })
})
