import { renderToStaticMarkup as render } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import type { GateDto, TaskEventDto, WorkItemDto } from '../src/contracts/api'
import { KernelTransport } from '../src/lib/transport'
import { fileRecords, type DetailState } from '../src/features/mission/EventEvidence'
import { TaskBrief } from '../src/features/mission/TaskBrief'
import { TaskFlow } from '../src/features/mission/TaskFlow'
import { taskFlow } from '../src/features/mission/taskFlowModel'
import { OrcaMessageRow } from '../src/features/mission/OrcaMessageRow'

const at = '2026-12-13T12:45:00Z'
const item: WorkItemDto = {
  id: 't', session_id: 's', plugin: 'sample', priority: 2, goal: '核实两份文件', access: 'worktree',
  state: 'working', iteration: 2, repo: null, parent_task_id: null, after_task_id: null,
  blocker: null, next_action: null, latest_result: null, artifacts: [], created_at: at, updated_at: at,
  active_job: { job_id: 'j', worker_id: 'w', worker_name: '校验节点', job_state: 'leased',
    executor: 'sample', started_at: at, completed_at: null, attempts: 1, fencing_token: 1 },
}
const transport = new KernelTransport()
const event = (id: string, data: Partial<TaskEventDto>): TaskEventDto => ({
  id, kind: 'progress', summary: '', actor: 'w', job_id: 'j', occurred_at: at, ...data,
})
const read = event('read', { path: 'src/index.ts', summary: '读取 index.ts +99 -54' })
const edit = event('edit', { path: read.path, additions: 2, deletions: 0 })
const report = { sha256: 'a'.repeat(64), title: '核对.md', kind: 'report', uri: 'https://invalid.test/not-a-download' }
const brief = (events: TaskEventDto[], detailState: DetailState = 'ready', task = item) =>
  render(<TaskBrief gates={[]} item={task} connected transport={transport} events={events} detailState={detailState} />)
const flow = (events: TaskEventDto[], detailState: DetailState = 'ready', task = item) =>
  render(<TaskFlow item={task} connected workers={[]} transport={transport} events={events} detailState={detailState} />)

describe('本任务的工具请求，不冒充写入结果', () => {
  it('同一路径的不同调用逐次保留；重复事件只列一次；不读取摘要、思考或参数', () => {
    const html = brief([read, edit, edit, event('write', { path: read.path, additions: 5 }),
      event('caption', { summary: '修改 fake.ts +100 −4', tool_args: { file_path: 'private.ts' } }),
      event('private', { thinking: '推理正文', path: 'private.log' }), event('beat', { kind: 'heartbeat', path: 'beat.log' })])
    expect(html).toContain('工具记录 3 条')
    expect(html.match(/src\/index.ts/g)).toHaveLength(3)
    expect(html).toContain('不代表已写入或最终差异')
    expect(html).toMatch(/>\+2<.*>−0<.*>\+5</)
    expect(html).not.toMatch(/fake|private|推理正文|beat.log|\+99|−54|\+7|已修改/)
  })

  it('单侧、零及无路径不丢；不填另一侧；摘要和缺失字段不生成证据', () => {
    const events = [event('a', { additions: 0 }), event('b', { deletions: 3 }), event('c', { path: '   ' }),
      event('d', { additions: Infinity }), event('e', { additions: null, deletions: null })]
    expect(taskFlow(item, events, 0).rows.map(r => r.event.id)).toEqual(['a', 'b'])
    expect(fileRecords(events)).toHaveLength(2)
    for (const html of [brief(events), flow(events)]) {
      expect(html.match(/未提供路径/g)).toHaveLength(2)
      expect(html).toMatch(/>\+0<.*>−3</)
      expect(html).not.toContain('−0')
    }
    expect(brief([event('f', { summary: 'src/app.ts:99 +12 −3' })])).not.toContain('data-task-evidence')
  })

  it('过滤无增删的 watchdog 探针标记路径，带计数时展示中文标签而非原始代码', () => {
    const marker = event('wd', { kind: 'watchdog_alert', path: 'watchdog:scope', summary: 'watchdog:scope' })
    const withCounts = event('wd2', { kind: 'watchdog_alert', path: 'watchdog:scope', additions: 1 })
    expect(fileRecords([read, marker])).toHaveLength(1)
    expect(brief([read, marker])).not.toContain('watchdog:scope')
    expect(brief([withCounts])).toContain('检测到执行范围偏移')
    expect(brief([withCounts])).not.toContain('<code><bdi>watchdog:scope</bdi></code>')
    expect(flow([marker])).toContain('检测到执行范围偏移')
    const chatHtml = render(<OrcaMessageRow message={{ id: marker.id, role: 'assistant', text: marker.summary,
      timestamp: Date.parse(at), turnId: 'turn', tools: [], event: marker }} />)
    expect(chatHtml).toContain('检测到执行范围偏移')
    expect(chatHtml).not.toContain('watchdog:scope')
  })

  it('路径只作纯文本，不当作文件、外链或行号依据', () => {
    const html = brief([event('x', { path: 'file:///tmp/示例.ts:11<img>' })])
    expect(html).toContain('示例.ts:11&lt;img&gt;')
    expect(html).not.toMatch(/<a |href=|<img|第 11 行|新增|删除/)
  })

  it.each(['done', 'failed', 'cancelled'] as const)('终态 %s 继续展示历史，但不覆盖附件计数', state => {
    const html = brief([edit], 'ready', { ...item, state, artifacts: [report] })
    expect(html).toContain('1 个文件')
    expect(html).not.toContain('task-tools-count')
    expect(html).toContain('data-event-evidence')
    expect(html).not.toContain(report.uri)
  })

  it('只有同卡精确摘要可关联报告，不因标题或单附件猜测', () => {
    const task = { ...item, artifacts: [report] }
    const artifact = event('artifact', { kind: 'artifact_registered', summary: report.title })
    for (const row of [artifact, { ...artifact, artifact_sha256: 'b'.repeat(64) }]) {
      expect(flow([row], 'ready', task)).not.toContain('下载 ')
    }
    const html = flow([{ ...artifact, artifact_sha256: report.sha256 }], 'ready', task)
    expect(html).toContain('/user/artifacts/' + report.sha256)
    expect(html).not.toContain(report.uri)
  })

  it('未完成首载或失败不显示零条；旧记录可读且标示未同步', () => {
    for (const state of ['loading', 'failed'] as const) {
      for (const html of [flow([edit], state), brief([edit], state)]) {
        expect(html).toContain('data-detail-state="' + state + '"')
        expect(html).not.toMatch(/暂无执行记录|0 步|src\/index/)
      }
    }
    expect(flow([])).toContain('暂无执行记录')
    for (const state of ['stale', 'refreshing'] as const) {
      expect(brief([edit], state)).toContain('上次记录')
      expect(flow([edit], state)).toContain(read.path!)
    }
  })

  it('停止过期、暂停、历史作业及断线的活动轨道', () => {
    const rows = [event('start', { kind: 'job_leased' }), edit]
    expect(flow(rows)).toContain('trace-live')
    expect(flow(rows, 'stale')).not.toContain('trace-live')
    expect(flow(rows, 'ready', { ...item, active_job: null })).not.toContain('trace-live')
    expect(flow(rows, 'ready', { ...item, state: 'cancelled' })).not.toContain('trace-live')
    expect(render(<TaskFlow item={item} events={rows} workers={[]} connected paused />)).not.toContain('trace-live')
    expect(render(<TaskFlow item={item} events={rows} workers={[]} connected={false} />)).not.toContain('trace-live')
  })

  it('已保留交付的协调重试只保留审计语气，不再把完成卡标红', () => {
    const done = { ...item, state: 'done' as const }
    const row = event('coordination', {
      kind: 'coordination_failed', superseded: true, summary: '新要求未生效，上次交付保持不变。',
    })
    const flowHtml = flow([row], 'ready', done)
    expect(flowHtml).toContain('协调记录')
    expect(flowHtml).not.toContain('探针拦截')
    expect(flowHtml).not.toContain('data-tone="danger"')
    const chatHtml = render(<OrcaMessageRow message={{ id: row.id, role: 'assistant', text: row.summary,
      timestamp: Date.parse(at), turnId: 'turn', tools: [], event: row }} />)
    expect(chatHtml).toContain('data-tone="neutral"')
    expect(chatHtml).toContain('上次交付保持不变')
  })

  it('只读旧快照不代替当前门禁，同名不同会话不展示', () => {
    const gate: GateDto = { id: 'g', task_id: item.id, session_id: item.session_id, state: 'open',
      kind: 'clarify', payload: { question: '需要补充吗？' }, expires_at: null, resolved_by: null, created_at: at }
    const task: WorkItemDto = { ...item, actions: [{ id: 'gate:g:answer', kind: 'command', tone: 'primary', label: '补充信息' }] }
    const view = (g: GateDto, detailState: DetailState = 'ready') => render(<TaskBrief gates={[g]} item={task} connected
      transport={transport} onAction={vi.fn()} detailState={detailState} />)
    expect(view(gate)).toContain('补充信息')
    expect(view(gate, 'stale')).toMatch(/disabled=""[^>]*>补充信息/)
    expect(view({ ...gate, session_id: 'other' })).not.toMatch(/补充信息|需要补充吗/)
    expect(view({ ...gate, state: 'closed' })).not.toContain('补充信息')
  })
})
