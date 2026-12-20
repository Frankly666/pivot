import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import type { WorkItemDto } from '../src/contracts/api'
import { SearchCommand, searchGroups, searchRows } from '../src/features/search/SearchCommand'
import { INITIAL_STATE, reduceConsoleState } from '../src/lib/store'
import MissionControlStage from '../src/features/mission/MissionControlStage'

const task: WorkItemDto = {
  id: 'task-one', session_id: 's', state: 'working', plugin: 'research', access: 'readonly',
  repo: null, priority: 2, goal: '核算数量', latest_result: null, blocker: null, next_action: null,
  artifacts: [], iteration: 1, parent_task_id: null, after_task_id: null, created_at: '', updated_at: '',
}
const finished: WorkItemDto = { ...task, id: 'task-two', state: 'done', latest_result: '余数' }
const archived: WorkItemDto = { ...task, id: 'task-three', state: 'cancelled' }

describe('work area interactions', () => {
  it('groups matching tasks once, including history, and searches result text', () => {
    const items = [finished, task, finished, archived]
    expect(searchRows(items, '余数')).toEqual([finished])
    expect(searchRows(items, ' TASK-three ')).toEqual([archived])
    expect(searchGroups(items, 'research').map(group => group.key)).toEqual(['running', 'completed', 'archived'])
    expect(searchRows(items, '数量')).toEqual([task, finished, archived])
    expect(searchGroups(items, '未命中')).toEqual([])
  })

  it('points to a real option and removes its reference when there are no matches', () => {
    const render = (query: string) => renderToStaticMarkup(<SearchCommand open query={query} items={[task, finished]}
      onQueryChange={vi.fn()} onOpenDetail={vi.fn()} onClose={vi.fn()} />)
    const result = render('核算')
    const active = result.match(/aria-activedescendant="([^"]+)"/)?.[1]
    expect(active).toBeTruthy()
    expect(result).toContain('id="' + active + '"')
    expect(result.match(/aria-selected="true"/g)).toHaveLength(1)
    const empty = render('未命中')
    expect(empty).not.toContain('aria-activedescendant=')
    expect(empty).toContain('清空并查看全部')
  })

  it('keeps a single primary action in the header and distinguishes a disconnected draft from dispatch', () => {
    const ready = reduceConsoleState(INITIAL_STATE, { type: 'snapshot', snapshot: { ...INITIAL_STATE, sessionId: 's' } })
    for (const view of [ready, reduceConsoleState(ready, { type: 'disconnect' })]) {
      const html = renderToStaticMarkup(<MissionControlStage view={view} dispatch={{} as never} theme="light-frost" />)
      expect(html.match(/data-board-dispatch/g)).toHaveLength(1)
      expect(html).toMatch(/data-mc="page-header"[^]*?data-board-dispatch[^]*?<\/header>/)
      expect(html).toContain(view.connected ? 'aria-label="新建任务"' : 'aria-label="打开对话"')
    }
  })
})
