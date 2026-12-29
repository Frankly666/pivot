/**
 * Dev-only interactive sandbox (`?demo=1`) so every visual & motion craft detail
 * can be experienced directly in Chrome without running the control-plane backend.
 * Tree-shaken completely out of production builds via `import.meta.env.DEV`.
 */
import { pushCraftNotification, pushProgressToast, pushStatusToast, updateProgressToast } from '../ui/CraftToast'
import { todoStorage } from '../features/mission/boardTodoStorage'
import { createDemoSeed } from './demoData'

export function installDemoFixtures(): void {
  if (typeof window === 'undefined') return
  const nativeFetch = window.fetch.bind(window)
  const { messages, tasks, gates, workers, plugins, dailyThreads, dailyMessages, dailyMessages2, capabilities, capabilityCatalog, hostPlugins, executorProfiles, schedules, ago, nowIso } = createDemoSeed()

  // Seed 2 local todos via real todoStorage so Episode 014 Todo Shatter + 016 Undo Ring work immediately
  try {
    const store = todoStorage('user:primary')
    if (store.read().records.length === 0) {
      store.write(undefined, {
        id: 'todo-demo-1',
        text: '体验碎块离场：点右上角「⋯ → 删除待办」（70ms 冲击 → 36/18/9px 材质碎块反弹 + 5 秒圆环撤销）',
        project: 'pivot-calibre',
        updatedAt: Date.now() - 300_000,
        revision: 'todo-demo-1',
      })
      store.write(undefined, {
        id: 'todo-demo-2',
        text: '核对双模超椭圆圆角、五级拟物按键压感与安全三角区浮层',
        project: 'pivot-calibre',
        updatedAt: Date.now() - 600_000,
        revision: 'todo-demo-2',
      })
    }
  } catch { /* ignore storage restrictions */ }

  let msgSeq = 10
  let sseCursor = 100
  const activeStreams = new Set<DemoEventSource>()
  const timers = new Set<number>()
  const schedule = (callback: () => void, delay: number, bucket?: Set<number>) => {
    const timer = window.setTimeout(() => {
      timers.delete(timer)
      bucket?.delete(timer)
      callback()
    }, delay)
    timers.add(timer)
    bucket?.add(timer)
    return timer
  }
  const clearBucket = (bucket: Set<number>) => {
    bucket.forEach(timer => {
      window.clearTimeout(timer)
      timers.delete(timer)
    })
    bucket.clear()
  }
  const clearTimers = () => {
    timers.forEach(timer => window.clearTimeout(timer))
    timers.clear()
  }

  class DemoEventSource extends EventTarget {
    url: string
    readyState = 1
    withCredentials = false
    onopen: ((ev: Event) => void) | null = null
    onmessage: ((ev: MessageEvent) => void) | null = null
    onerror: ((ev: Event) => void) | null = null
    private openTimer: number
    constructor(url: string | URL) {
      super()
      this.url = String(url)
      activeStreams.add(this)
      this.openTimer = schedule(() => {
        this.onopen?.(new Event('open'))
        this.dispatchEvent(new Event('open'))
      }, 25)
    }
    close() {
      this.readyState = 2
      window.clearTimeout(this.openTimer)
      timers.delete(this.openTimer)
      activeStreams.delete(this)
      if (activeStreams.size === 0) clearTimers()
    }
  }

  const emitSse = (eventName: string, payload: Record<string, unknown>) => {
    const id = String(++sseCursor)
    const data = JSON.stringify(payload)
    activeStreams.forEach((es) => {
      if (es.readyState !== 1) return
      es.dispatchEvent(new MessageEvent(eventName, { data, lastEventId: id }))
    })
  }

  ;(window as unknown as { EventSource: typeof DemoEventSource }).EventSource = DemoEventSource

  const json = (data: unknown) =>
    Promise.resolve(new Response(JSON.stringify(data), { status: 200, headers: { 'Content-Type': 'application/json' } }))

  window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    if (!url.includes('/api/v1/user/')) return nativeFetch(input, init)

    const method = (init?.method || 'GET').toUpperCase()
    if (url.includes('/user/snapshot')) {
      return json({ session_id: 'user:primary', active_turn: null, paused: false, messages, tasks, gates, preferences: { 'model.worker': '' }, workers, plugins })
    }
    if (url.includes('/user/settings')) {
      return json({
        paused: false,
        model: 'hy4std',
        model_catalog: { state: 'verified', checked_at: ago(2), message: '', models: [{ id: 'hy4std', image_input: true, max_input_tokens: 200000 }, { id: 'hy4flash', image_input: true, max_input_tokens: 128000 }] },
        model_console: { state: 'unconfigured', embed_url: null, open_url: null, message: '演示模式下暂不嵌入本地 Magpie 服务，看板、日常对话与全部设置均可正常体验。' },
        ui_schema: [],
        channels: [{ name: 'web', status: 'online' }],
      })
    }
    if (url.includes('/user/workbench')) {
      return json({
        state: 'unconfigured',
        embed_url: null,
        open_url: null,
        message: '演示模式下暂不嵌入本地 Magpie 服务，你仍可使用看板、日常对话与全部设置。',
      })
    }
    if (url.includes('/user/messages') && method === 'POST') {
      const postTimers = new Set<number>()
      init?.signal?.addEventListener('abort', () => clearBucket(postTimers), { once: true })
      const body = init?.body ? JSON.parse(String(init.body)) as { text?: string; client_message_id?: string } : {}
      const text = body.text?.trim() || '新消息'
      const turnId = `turn-${++msgSeq}`
      const userMsg = { id: `msg-${++msgSeq}`, session_id: 'user:primary', channel: 'web', client_message_id: body.client_message_id || `cm-${msgSeq}`, role: 'user', text, blocks: [], status: 'processing', turn_id: turnId, created_at: nowIso() }
      messages.push(userMsg)
      // Emit live SSE user message + active turn so 3x3 breathing dot-matrix indicator appears immediately
      schedule(() => {
        emitSse('message', { session_id: 'user:primary', message: userMsg })
        emitSse('turn', { session_id: 'user:primary', channel: 'web', phase: 'start', turn_id: turnId })
      }, 30, postTimers)
      schedule(() => emitSse('turn_status', {
        session_id: 'user:primary', turn_id: turnId, phase: 'thinking',
        label: '正在分析目标与上下文…', thinking: '核对在线执行器、历史回合与任务状态…',
      }), 90, postTimers)
      schedule(() => emitSse('turn_status', {
        session_id: 'user:primary', turn_id: turnId, phase: 'tool_running',
        label: '正在读取看板与任务状态…',
        steps: [
          { id: 's1', tool: 'lookup', kind: 'search', label: '读取在线 Agent 与路由策略', status: 'done', duration_ms: 140 },
          { id: 's2', tool: 'lookup', kind: 'read', label: '核对 PIV-128 / PIV-130 任务状态', status: 'running' },
        ],
      }), 420, postTimers)
      schedule(() => emitSse('turn_status', {
        session_id: 'user:primary', turn_id: turnId, phase: 'done', label: '已完成分析与任务核对…',
        steps: [
          { id: 's1', tool: 'lookup', kind: 'search', label: '读取在线 Agent 与路由策略', status: 'done', duration_ms: 140 },
          { id: 's2', tool: 'lookup', kind: 'read', label: '核对 PIV-128 / PIV-130 任务状态', status: 'done', duration_ms: 540 },
        ],
      }), 960, postTimers)
      const progId = pushProgressToast('Super Agent 正在分析指令…', 28)
      schedule(() => updateProgressToast(progId, { progress: 74 }), 420, postTimers)
      schedule(() => {
        const replyMsg = {
          id: `msg-${++msgSeq}`, session_id: 'user:primary', channel: 'web', client_message_id: `cm-${msgSeq}`, role: 'assistant',
          text: `已收到指令「${text}」并完成全链路闭环：\n\n1. 已在底栏胶囊原点触发 **冷银光学折射冲击波**，卡片同步完成径向推开与边线扫光；\n2. 居中舞台按 \`cubic-bezier(.32, .72, 0, 1)\` 实心同轴生长，零白板空帧。`,
          blocks: [{ kind: 'reasoning', text: '核对光学冲击波能量衰减曲线与居中舞台实时几何锚点。', duration_ms: 820 }],
          status: 'done', turn_id: turnId, created_at: nowIso(),
        }
        userMsg.status = 'done'
        messages.push(replyMsg)
        emitSse('message', { session_id: 'user:primary', message: replyMsg })
        emitSse('turn', { session_id: 'user:primary', channel: 'web', phase: 'end', turn_id: turnId, status: 'done' })
        updateProgressToast(progId, { text: 'Super Agent 已回复', done: true })
      }, 1200, postTimers)
      return json({ accepted: true, turn_id: turnId, message: userMsg })
    }
    if (url.includes('/user/messages')) return json(messages)
    if (url.includes('/user/workers')) return json(workers)
    if (url.includes('/user/navigation')) return json({ revision: 1, order: [] })
    if (url.includes('/user/release-status')) {
      return json({
        state: 'current',
        current: { version: '2.4.1', build_id: 'f421fe78' },
        target: null,
        checked_at: ago(3),
        valid_until: new Date(Date.now() + 86_400_000).toISOString(),
        findings: [],
      })
    }
    if (url.includes('/user/capabilities')) return json(url.includes('catalog_only=true') ? capabilityCatalog : capabilities)
    if (url.includes('/user/host/plugins')) return json(hostPlugins)
    if (url.includes('/user/executor-profiles')) return json(executorProfiles)
    if (url.includes('/user/plugins/imports')) return json([])
    if (url.includes('/user/plugins')) return json(plugins)
    if (url.includes('/user/schedules/unread')) return json({ unread_count: 1 })
    if (url.includes('/user/schedules')) return json(schedules)
    if (/\/user\/daily\/?(\?.*)?$/.test(url)) return json(dailyThreads)
    if (url.includes('/user/daily/thr-1')) return json(dailyMessages)
    if (url.includes('/user/daily/thr-2')) return json(dailyMessages2)
    if (url.includes('/user/daily/')) return json([])
    if (url.includes('/user/gates/') && method === 'POST') {
      pushStatusToast('审批决定已提交', 'ok', 3000)
      return json({ ok: true })
    }
    if (url.includes('/user/tasks/') && url.includes('/priority') && method === 'POST') {
      const id = url.match(/\/user\/tasks\/([^/]+)\//)?.[1]
      const body = init?.body ? JSON.parse(String(init.body)) as { priority?: number } : {}
      const found = tasks.find((t) => t.id === id)
      if (found && typeof body.priority === 'number') {
        found.priority = body.priority
        found.updated_at = nowIso()
        emitSse('task', { session_id: 'user:primary', task: found })
        pushStatusToast(`已调整优先级为 P${body.priority}`, 'ok', 2400)
        return json(found)
      }
    }
    if (url.includes('/user/tasks/')) {
      const id = url.match(/\/user\/tasks\/([^/?]+)/)?.[1]
      if (url.includes('/git-snapshots') || url.includes('/equipment')) return json([])
      if (url.includes('/walkers')) {
        return json([{
          job_id: `job-${id ?? 'demo'}`,
          worker_id: 'wk-local',
          worker_name: 'mac-studio-01',
          executor: 'codex',
          state: 'completed',
          iteration: 1,
          access: 'worktree',
          readonly_only: false,
          takeover_ready: false,
          shell_ready: false,
          resume_ready: false,
          reason: '演示环境提供只读执行回显，未挂载实时 PTY。',
          workspace_path: '/workspace/pivot-calibre',
        }])
      }
      const task = tasks.find((t) => t.id === id) ?? tasks[0]
      return json({
        task,
        gates: gates.filter((g) => g.task_id === task.id),
        events: [
          { id: 'ev-1', task_id: task.id, kind: 'started', summary: '已分配至本机节点 mac-studio-01 (codex)', occurred_at: ago(14) },
          { id: 'ev-2', task_id: task.id, kind: 'progress', summary: '完成 013 物理冲击波与 015 FLIP 连续性编舞', occurred_at: ago(8) },
          { id: 'ev-3', task_id: task.id, kind: 'progress', summary: '通过 90/90 单测与 21 状态零溢出审计', occurred_at: ago(3) },
        ],
      })
    }
    if (url.includes('/user/executor-detection')) return json({ codex: { installed: true, adapter: true }, claude: { installed: true, adapter: true } })
    return json({})
  }

  // Trigger Episode 016 Notification Stack sample cleanly below topbar (auto-clears on mobile after 3.2s)
  schedule(() => {
    pushCraftNotification('演示模式已就绪', '点底栏 ∞ 触发冲击波、点卡片看连续展开、点归档看材质微块消散。', 'ok')
    schedule(() => {
      pushCraftNotification('PIV-128 待审批', '点击卡片「查看请求」体验居中弹窗与直给输入框。', 'wait')
    }, 620)
  }, 1400)
}
