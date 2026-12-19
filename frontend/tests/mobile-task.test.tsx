import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import type { GateDto, WalkerDto, WorkItemDto } from '../src/contracts/api'
import { TaskBrief } from '../src/features/mission/TaskBrief'
import { TaskPanel } from '../src/features/mission/TaskPanel'
import { TaskFlow } from '../src/features/mission/TaskFlow'
import { TakeoverPanel } from '../src/features/mission/TakeoverPanel'
import { KernelTransport } from '../src/lib/transport'

const at = '2026-12-12T00:00:00Z'
const item: WorkItemDto = {
  id: 'sample', session_id: 'session', plugin: 'review', goal: '核对报告', priority: 2,
  access: 'worktree', state: 'waiting', iteration: 1, repo: null, parent_task_id: null,
  after_task_id: null, blocker: null, next_action: null, latest_result: null, artifacts: [],
  created_at: at, updated_at: at,
}
const worker: WalkerDto = {
  worker_id: 'worker-1', worker_name: '校验节点', executor: 'sample', job_id: 'job-1',
  iteration: 1, state: 'done', access: 'worktree', readonly_only: false, takeover_ready: true,
  workspace_path: '/worktrees/' + 'large-project/'.repeat(10),
}

describe('单卡窄屏入口', () => {
  it('七路并行仅初显三路，提供额外分支数与节点标签，终端按作业匹配', () => {
    const events = Array.from({ length: 7 }, (_, i) => ({
      id: String(i), kind: 'job_leased', summary: 'Worker 节点' + i + ' 已领取任务',
      actor: 'worker-1', job_id: 'job-' + i, occurred_at: at,
    }))
    const html = renderToStaticMarkup(<TaskFlow item={item} events={events} workers={[]}
      walkers={[worker]} connected onTerminal={vi.fn()} />)
    expect(html).toContain('aria-label="展开另外 4 条并行分支"')
    expect(html).toContain('aria-label="高亮 节点2"')
    expect(html).not.toContain('高亮 节点3')
    expect(html.match(/打开终端/g)).toHaveLength(1)
  })

  it('只在本任务的开放探针上提供带标签的纠偏输入', () => {
    const gate: GateDto = { id: 'gate', session_id: 'session', task_id: item.id, kind: 'clarify',
      payload: {}, state: 'open', expires_at: null, resolved_by: null, created_at: at }
    const event = { id: 'event', kind: 'probe_blocked', occurred_at: at, gate_id: gate.id, actor: 'w', summary: '待核对' }
    const view = (g: GateDto) => renderToStaticMarkup(<TaskFlow item={item} gates={[g]} events={[event]}
      workers={[]} transport={new KernelTransport()} connected />)
    const html = view(gate)
    expect(html).toContain('aria-label="处理探针拦截"')
    expect(html).toContain('aria-label="补充纠偏指令"')
    expect(view({ ...gate, state: 'closed' })).not.toContain('终止步骤')
    expect(view({ ...gate, task_id: 'other' })).not.toContain('终止步骤')
  })

  it('长路径保持可复制，选择节点与恢复入口遵守会话权限和状态', () => {
    const view = (...walkers: WalkerDto[]) => renderToStaticMarkup(<TakeoverPanel
      item={item} walkers={walkers} transport={new KernelTransport()} onClose={vi.fn()} />)
    const readonly: WalkerDto = { ...worker, job_id: 'job-2', readonly_only: true, access: 'readonly' }
    const html = view(worker, readonly)
    expect(html).toContain('aria-label="选择执行节点"')
    expect(html).toContain(`aria-label="复制工作区路径，${worker.workspace_path}"`)
    expect(html).toContain(worker.workspace_path)
    expect(html).not.toContain('尝试恢复原会话')
    expect(view({ ...worker, executor: 'claude-code' })).toContain('尝试恢复原会话')
    expect(view({ ...readonly, executor: 'claude-code' })).not.toContain('尝试恢复原会话')
    expect(view({ ...worker, state: 'leased' })).toContain('暂停接管')
    expect(view({ ...worker, state: 'leased', takeover_ready: false })).not.toContain('暂停接管')
  })
})

describe('紧凑任务标题和附件入口', () => {
  const transport = new KernelTransport()
  const title = '核对多个区域的样本数据和计算结果'
  const report = { sha256: 'a'.repeat(64), title: '报告.md', kind: 'report', uri: '/report' }
  function render(task: WorkItemDto, gates: GateDto[] = []) {
    const brief = <TaskBrief item={task} gates={gates} transport={transport} connected />
    return renderToStaticMarkup(<TaskPanel item={task} brief={brief} transport={transport}
      connected events={[]} workers={[]} onClose={vi.fn()}><p>对话内容</p></TaskPanel>)
  }

  it('完成卡仅在标题显示文件数，原生折叠内部保留预览和下载', () => {
    const html = render({ ...item, goal: title, state: 'done', artifacts: [report] })
    expect(html).not.toMatch(/<details[^>]* open/)
    const header = html.split('</summary>')[0]!
    expect(header).toContain(title)
    expect(header).toContain('已完成')
    expect(header).toContain('1 个文件')
    expect(html).toContain('aria-label="下载 报告.md"')
    expect(html).toContain('/user/artifacts/' + report.sha256)
    expect(html).toContain('aria-label="流程线"')
    expect(html).toContain('id="tab-terminal"')
    expect(html).not.toContain('id="tab-chat"')
    expect(html).not.toContain('data-takeover-panel')
  })

  it('普通执行卡不展示空附件，处理、失败或当前卡开放门禁默认展开', () => {
    const working = { ...item, state: 'working' as const }
    const gate: GateDto = { id: 'g', session_id: item.session_id, task_id: item.id, state: 'open',
      kind: 'review', payload: { question: '是否确认交付？' }, expires_at: null, resolved_by: null, created_at: at }
    const normal = render(working, [{ ...gate, task_id: 'another' }])
    expect(normal).not.toMatch(/<details[^>]* open/)
    expect(normal).not.toContain('task-files-count')
    expect(normal).not.toContain('是否确认交付？')
    expect(render(working, [gate])).toMatch(/<details[^>]* open/)
    expect(render(item)).toMatch(/<details[^>]* open/)
    expect(render({ ...item, state: 'failed' })).toMatch(/<details[^>]* open/)
  })
})
