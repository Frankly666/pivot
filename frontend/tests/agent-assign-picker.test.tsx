import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { AgentAssignPicker } from '../src/features/mission/AgentAssignPicker'

describe('AgentAssignPicker', () => {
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

  it('keeps component under 300 lines with zero forbidden tokens or literal colors', () => {
    const src = readFileSync(resolve(__dirname, '../src/features/mission/AgentAssignPicker.tsx'), 'utf-8')
    expect(src.split('\n').length).toBeLessThanOrEqual(300)
    expect(src).not.toMatch(/Sparkles|✦|backdrop-filter|#[0-9a-fA-F]{3,8}|rgba?\(/)
  })
})
