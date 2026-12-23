import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import { ModelPicker } from '../src/features/mission/ModelPicker'

const models = [
  'workbuddy/hy4std',
  'workbuddy/hy4flash',
  'auto/glm-5.4',
  'auto/kimi-k3.1-pro',
  'codex/gpt-6.3-astra',
  'cursor/gemini-helium@1m',
]

describe('conversation model picker', () => {
  it('shows the inherited model instead of hiding it behind a generic default label', () => {
    const html = renderToStaticMarkup(<ModelPicker
      value={null}
      models={models}
      defaultModel="workbuddy/hy4std"
      onChange={vi.fn()}
    />)
    expect(html).toContain('>hy4std<')
    expect(html).toContain('aria-label="对话模型，hy4std"')
    expect(html).toContain('下一条消息生效')
  })

  it('shows an explicit per-conversation model without changing the default', () => {
    const html = renderToStaticMarkup(<ModelPicker
      value="codex/gpt-6.3-astra"
      models={models}
      defaultModel="workbuddy/hy4std"
      onChange={vi.fn()}
    />)
    expect(html).toContain('>gpt-6.3-astra<')
    expect(html).toContain('aria-label="对话模型，gpt-6.3-astra"')
  })
})
