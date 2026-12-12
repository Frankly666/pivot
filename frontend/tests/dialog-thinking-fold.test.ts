import { describe, expect, it } from 'vitest'
import { orcaTurnFold } from '../src/features/mission/orcaTurnSlots'
import type { OrcaTranscriptRow } from '../src/features/mission/orcaTurnSlots'
import type { OrcaChatMessage } from '../src/features/mission/orcaChatAdapter'
const m = (id: string, role: OrcaChatMessage['role'], text = ''): OrcaChatMessage =>
  ({ id, role, text, timestamp: 0, turnId: 'T', state: 'completed', tools: [] })
const row = (id: string, role: OrcaChatMessage['role'], text = '') =>
  ({ kind: 'message' as const, id, turnKey: 'T', message: m(id, role, text) })
const describeFold = (rows: OrcaTranscriptRow[], expanded = false) => {
  const keys = rows.map(() => 'T' as string | undefined)
  const f = orcaTurnFold({ rows, turnKeys: keys, settledTurnKeys: new Set(['T']),
    expandedTurnKeys: expanded ? new Set(['T']) : new Set<string>() })
  return { ...f, folded: [...f.foldedRows], foldable: [...f.foldableTurnKeys] }
}
describe('Orca nativeChatTurnFold / nativeChatTurnAnswerRows', () => {
  // Orca HEAD: collapsed answers [2], foldedRows [1]; expanded foldedRows [].
  it('[user, reasoning, assistant] folds the thought while collapsed and shows it above the answer when expanded', () => {
    const rows = [row('u','user','prompt'), row('r','reasoning','真实思考'), row('a','assistant','答复')]
    const collapsed = describeFold(rows)
    expect(collapsed.folded).toEqual([1])
    expect(collapsed.foldable).toEqual(['T'])
    const expanded = describeFold(rows, true)
    expect(expanded.folded).toEqual([])
    expect(expanded.foldable).toEqual(['T'])
  })
  it('[user, assistant, reasoning] leaves the assistant answer and folds the trailing thought', () => {
    const rows = [row('u','user','prompt'), row('a','assistant','答复'), row('r','reasoning','真实思考')]
    expect(describeFold(rows).folded).toEqual([2])
  })
})
