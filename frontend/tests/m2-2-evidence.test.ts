import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import type { MessageReceiptDto, TaskEventDto } from '../src/contracts/api'
import { flattenForSummary, isSafeLink, renderInline, renderMarkdown } from '../src/lib/markdown'
import { accessLabel, actorLabel, eventLabel, gateLabel, isHeartbeatEvent, sortEvents, STATE_LABELS } from '../src/lib/labels'
import { TaskTimeline, visibleEvents } from '../src/features/mission/TaskTimeline'
import ReportArtifactCard, { decodeReport, REPORT_PREVIEW_BYTES } from '../src/features/mission/ReportArtifactCard'
import { MissionCard } from '../src/features/mission/MissionCard'
import { MissionTaskModal } from '../src/features/mission/MissionTaskModal'
import { KernelTransport } from '../src/lib/transport'

const event = (id: string, kind: string, occurred_at: string, summary = kind): TaskEventDto => ({ id, kind, summary, actor: 'wrk_1', occurred_at })

describe('labels: one task reads the same on its card and in its detail', () => {
  it('maps access and state to Chinese and never leaks the raw value', () => {
    expect(accessLabel('readonly')).toBe('只读')
    expect(accessLabel('worktree')).toBe('改代码')
    expect(accessLabel('external')).toBe('对外发布')
    expect(accessLabel('future')).toBe('future')
    expect(STATE_LABELS).toEqual({ queued: '排队中', working: '进行中', waiting: '待拍板', done: '已完成', failed: '已失败', cancelled: '已取消' })
  })

  it('shows event kinds in Chinese, an unknown kind as 事件, and drops heartbeats', () => {
    expect(eventLabel('task_created')).toBe('创建任务')
    expect(eventLabel('progress')).toBe('执行进度')
    expect(eventLabel('gate_accept')).toBe('已采纳')
    expect(eventLabel('something_new')).toBe('事件')
    expect(isHeartbeatEvent('heartbeat')).toBe(true)
    expect(isHeartbeatEvent('progress')).toBe(false)
    expect(actorLabel('router')).toBe('主脑')
    expect(actorLabel('user')).toBe('你')
    expect(actorLabel('wrk_abc')).toBe('Worker')
    expect(actorLabel('other')).toBeNull()
    expect(gateLabel('review')).toBe('待验收')
    expect(gateLabel(undefined)).toBeNull()
  })

  it('orders events oldest first and keeps ledger order for equal timestamps', () => {
    const ordered = sortEvents([event('c', 'x', '2026-12-05T00:00:02Z'), event('a', 'x', '2026-12-05T00:00:01Z'), event('b', 'x', '2026-12-05T00:00:01Z')])
    expect(ordered.map((e) => e.id)).toEqual(['a', 'b', 'c'])
  })
})

describe('timeline', () => {
  const many = Array.from({ length: 12 }, (_, i) => event(`e${i}`, 'progress', `2026-12-05T00:00:${String(i).padStart(2, '0')}Z`, `步骤 ${i}`))
  many.splice(3, 0, event('hb', 'heartbeat', '2026-12-05T00:00:03Z', '心跳'))

  it('filters heartbeats and shows the most recent 8 steps in time order', () => {
    expect(visibleEvents(many)).toHaveLength(12)
    const html = renderToStaticMarkup(createElement(TaskTimeline, { events: many }))
    expect(html).toContain('data-task-timeline="collapsed"')
    expect((html.match(/class="timeline__step"/g) ?? []).length).toBe(8)
    expect(html).toContain('展开全部 12 条')
    expect(html).not.toContain('心跳')
    expect(html).toContain('步骤 11')
    expect(html).not.toContain('步骤 3<')
    // An unknown kind reads 事件; inline Markdown in the summary is rendered, never raw.
    const unknown = renderToStaticMarkup(createElement(TaskTimeline, { events: [event('u', 'brand_new', '2026-12-05T00:00:00Z', '含 **粗体**')] }))
    expect(unknown).toContain('>事件</span>')
    expect(unknown).toContain('<strong>粗体</strong>')
    expect(unknown).not.toContain('展开全部')
  })

  it('shows an explicit empty state', () => {
    expect(renderToStaticMarkup(createElement(TaskTimeline, { events: [event('hb', 'heartbeat', '2026-12-05T00:00:00Z')] }))).toContain('data-task-timeline="empty"')
  })
})

describe('lightweight Markdown (React elements, no innerHTML)', () => {
  const sample = [
    '# 标题',
    '',
    '段落 **粗体** `code` [链接](https://example.invalid/a) [危险](javascript:alert(1)) [协议相对](//example.invalid/c)',
    '',
    '- 甲',
    '- 乙',
    '',
    '1. 一',
    '2. 二',
    '',
    '```py',
    'print("<b>原样</b>")',
    '```',
    '',
    '| 状态 | 含义 |',
    '| --- | --- |',
    '| done | 已完成 |',
  ].join('\n')

  it('renders headings, bold, code, lists, fenced code, tables and safe links', () => {
    const html = renderToStaticMarkup(createElement('div', null, renderMarkdown(sample)))
    expect(html).toContain('<h2 class="md-heading">标题</h2>')
    expect(html).toContain('<strong>粗体</strong>')
    expect(html).toContain('<code class="md-inline-code">code</code>')
    expect(html).toContain('<ul class="md-list"><li>甲</li><li>乙</li></ul>')
    expect(html).toContain('<ol class="md-list"><li>一</li><li>二</li></ol>')
    expect(html).toContain('class="md-code" data-lang="py"')
    expect(html).toContain('class="md-code__header"')
    expect(html).toContain('class="md-code__pre"')
    // Code blocks are text, never markup.
    expect(html).toContain('&lt;b&gt;原样&lt;/b&gt;')
    expect(html).toContain('class="chat-md-table md-table-scroll"')
    expect(html).toContain('<table class="md-table">')
    expect(html).toContain('<td>已完成</td>')
    // Only http/https become anchors; they open in a new window with rel=noreferrer.
    expect(html).toContain('<a href="https://example.invalid/a" target="_blank" rel="noreferrer">链接</a>')
    expect(html).not.toContain('javascript:')
    expect(html).not.toContain('//example.invalid/c"')
    expect(isSafeLink('http://a.invalid/x')).toBe(true)
    expect(isSafeLink('https://a.invalid/x')).toBe(true)
    expect(isSafeLink('javascript:alert(1)')).toBe(false)
    expect(isSafeLink('//a.invalid/x')).toBe(false)
    expect(isSafeLink('/relative')).toBe(false)
  })

  it('keeps card summaries to inline styles and strips block markers', () => {
    expect(flattenForSummary('# 标题一\n\n正文 **粗体**\n- 列表项\n```py\ncode\n```\n| a | b |\n| --- | --- |\n| 1 | 2 |')).toBe('标题一 正文 **粗体** 列表项 a · b 1 · 2')
    expect(flattenForSummary('## 列表与代码\n1. 有序一\n> 引用')).toBe('列表与代码 有序一 引用')
    expect(flattenForSummary('t1-scratch 待办事项共 **1 项**:\n- [ ] **12 月中旬前**: 完成全量发布评审。')).toBe('t1-scratch 待办事项共 **1 项**: · **12 月中旬前**: 完成全量发布评审。')
    expect(flattenForSummary('计划:\n- [x] 灰度\n* [ ] 回归\n+ [ ] 发布\n1. [ ] 复盘')).toBe('计划: · 灰度 · 回归 · 发布 · 复盘')
    const html = renderToStaticMarkup(createElement('p', { className: 'card__summary' }, renderInline(flattenForSummary(sample))))
    expect(html).not.toContain('md-paragraph')
    expect(html).not.toContain('<h2')
    expect(html).not.toContain('**')
    expect(html).toContain('<strong>粗体</strong>')
  })
})

describe('inline report', () => {
  const artifact = { kind: 'report', uri: '/api/v1/user/artifacts/abc', sha256: 'abc', title: '报告', size: 12 }
  const html = () => renderToStaticMarkup(createElement(ReportArtifactCard, { artifact, href: '/api/v1/user/artifacts/abc', transport: new KernelTransport('/api/v1') }))

  it('shows loading and failure states, and always offers the original', () => {
    const out = html()
    expect(out).toContain('data-report-state="loading"')
    expect(out).toContain('正在读取报告')
    expect(out).toContain('<a class="report__open" href="/api/v1/user/artifacts/abc" target="_blank" rel="noreferrer">打开原文</a>')
  })

  it('caps the preview at 256 KB and keeps a whole report intact', () => {
    expect(REPORT_PREVIEW_BYTES).toBe(256 * 1024)
    const small = new TextEncoder().encode('# 标题\n\n正文')
    expect(decodeReport(small.buffer)).toEqual({ text: '# 标题\n\n正文', truncated: false })
    const big = new TextEncoder().encode('甲'.repeat(200000)).buffer  // 600 KB of UTF-8
    const head = decodeReport(big)
    expect(head.truncated).toBe(true)
    expect(new TextEncoder().encode(head.text).byteLength).toBeLessThanOrEqual(REPORT_PREVIEW_BYTES)
    expect(head.text.startsWith('甲甲甲')).toBe(true)
    // A multi-byte character cut by the byte limit is not left half-decoded.
    expect(head.text.endsWith('甲')).toBe(true)
  })
})

describe('surfaces', () => {
  const item = {
    id: 'tsk_1', session_id: 'user:primary', state: 'failed' as const, plugin: 'code-change', access: 'worktree' as const, repo: null, priority: 2,
    goal: '修错别字', latest_result: null, blocker: '本机 Worker 只接只读任务', next_action: null, artifacts: [], iteration: 1,
    parent_task_id: null, after_task_id: null, created_at: '2026-12-05T00:00:00Z', updated_at: '2026-12-05T00:00:00Z',
  }

  it('card: official 12px status glyph and short state word', () => {
    const html = renderToStaticMarkup(createElement(MissionCard, {
      item, gates: [], connected: true, onOpenDetail: () => undefined,
    }))
    expect(html).toContain('data-status="failed"')
    expect(html).toContain('已失败')
    expect(html).not.toContain('受阻')
    // Step3 dialog: the kernel task id (tsk_…) is not rendered in the identifier slot.
    expect(html).not.toContain('card__identifier')
    expect(html.replace(/ data-mission-card-id="[^"]*"/, '')).not.toContain('tsk_')
    expect(html).not.toContain('card__input-capsule')
    expect(html).toContain('本机 Worker 只接只读任务')
    expect(html).not.toContain('followup')
  })

  it('detail: same state word as the card, Chinese access, plugin id only in the facts row', () => {
    const receipt: MessageReceiptDto = { message_id: 'm', session_id: 's', client_message_id: 'c', turn_id: 't', status: 'pending', duplicate: false }
    const html = renderToStaticMarkup(createElement(MissionTaskModal, {
      item, connected: true, onClose: () => undefined, onContinue: async () => receipt,
      transport: new KernelTransport('/api/v1'), tasks: [], preferences: {}, activeTurnId: null, activeTurnStatus: null, dispatchedTurnId: null,
      onConfigureModel: () => undefined,
    }))
    expect(html).toContain('mission-action-badge is-archived')
    expect(html).toContain('已失败')
    expect(html).toContain('<dt>权限</dt><dd>改代码</dd>')
    expect(html).toContain('<dt>插件</dt><dd>code-change</dd>')
    expect(html).not.toContain('readonly')
    expect(html).not.toContain('mission-task-meta__plugin')
    // Terminal states keep the same-family composer instead of a read-only footer.
    expect(html).toContain('data-mc="comment-composer"')
    expect(html).toContain('留下评论')
    expect(html).not.toContain('mission-modal-foot__state')
  })
})
