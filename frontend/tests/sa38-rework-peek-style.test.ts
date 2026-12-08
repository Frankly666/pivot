/** SA-38 rework module 2 · peek header/sheet Multica vendor copy + kernel text forwarding. */
import { describe, expect, it } from 'vitest'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import type { WorkItemDto } from '../src/contracts/api'
import { MissionTaskModal } from '../src/features/mission/MissionTaskModal'
import { KernelTransport } from '../src/lib/transport'

const designSystem = readFileSync(new URL('../src/styles/design-system.css', import.meta.url), 'utf8')
const modalSource = readFileSync(new URL('../src/features/mission/MissionTaskModal.tsx', import.meta.url), 'utf8')
const stageSource = readFileSync(new URL('../src/features/mission/MissionControlStage.tsx', import.meta.url), 'utf8')

function item(overrides: Partial<WorkItemDto> = {}): WorkItemDto {
  return {
    id: 'tsk_1', session_id: 'user:primary', state: 'working', plugin: 'x', access: 'readonly', repo: null, priority: 2,
    goal: '任务目标', latest_result: '结论', blocker: null, next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '', updated_at: '', ...overrides,
  }
}
const peek = (state: WorkItemDto['state']) => renderToStaticMarkup(createElement(MissionTaskModal, {
  variant: 'peek', item: item({ state }), gates: [], connected: true, onClose: () => undefined,
  onContinue: async () => ({ message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: 't', status: 'pending' as const, duplicate: false }),
  transport: new KernelTransport('/api/v1'), tasks: [], preferences: {}, activeTurnId: null, activeTurnStatus: null,
  dispatchedTurnId: null, onConfigureModel: () => undefined, onRunAction: () => undefined,
}))

describe('SA-38 rework · one vendor h-12 header', () => {
  it('renders the kernel actions inside mission-modal-bar, not as a second bar', () => {
    const header = modalSource.match(/<header className="mission-modal-bar">[\s\S]*?<\/header>/)?.[0] ?? ''
    expect(header).toContain('data-peek-kernel-actions')
    expect(header).toContain('data-mission-walker-jump')
    expect(modalSource).not.toMatch(/<\/header>[\s\S]{0,400}className="mission-peek__actions"/)
  })

  it('uses vendor 4/8px gaps and drops overflow-x / empty spacer / homemade divider', () => {
    const actions = designSystem.match(/\.mission-peek__actions \{[^}]*\}/)?.[0] ?? ''
    expect(actions).toContain('gap: 4px;')
    expect(actions).not.toContain('gap: 6px')
    expect(actions).not.toContain('overflow-x')
    expect(designSystem).toContain('.mission-peek .mission-modal-bar { gap: 8px; min-height: 48px;')
    expect(designSystem).not.toContain(".mission-peek__actions::after")
    expect(designSystem).toContain('.mission-peek__action-alt::after')
  })
})

describe('SA-38 rework · peek CardSheet copied from vendor SheetContent', () => {
  it('uses the 320px right sheet, rounded-xl floating panel, h-12 header and sticky footer', () => {
    const sheet = designSystem.match(/\.mission-peek__sheet \{[^}]*\}/)?.[0] ?? ''
    expect(sheet).toContain('width: 320px;')
    expect(sheet).toContain('border-radius: var(--ds-radius-xl)')
    expect(sheet).toContain('var(--ds-floating-shadow)')
    expect(sheet).not.toContain('bottom: 96px')
    expect(designSystem).not.toMatch(/\.mission-peek__sheet \.card-sheet \{[^}]*height: 156px/)
    expect(designSystem).toContain('.mission-peek__sheet .card-sheet__head { flex: none; margin: 0; border-bottom: 1px solid var(--ds-border); }')
    expect(designSystem).toContain('.mission-peek__sheet .card-sheet__footer { position: sticky; bottom: 0;')
  })

  it('forwards the typed sheet followup text, and drops the redundant 「查看详情」 sheet', () => {
    expect(stageSource).toMatch(/execute\(\{ action, context, commandId: '', text \}\)/)
    expect(peek('done')).not.toContain('data-peek-entry')
    expect(peek('working')).toContain('data-peek-entry')
  })
})
