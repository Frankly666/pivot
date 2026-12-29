import { useEffect, useState } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Check, Send, FileText, RefreshCw, X } from 'lucide-react'
import type { WorkItemDto } from '../../contracts/api'
import { browserPreferences } from '../../lib/prefs'
import { requestUuid } from '../../lib/ids'
import { getSharedTransport } from '../../entities/conversation/conversationTransport'
import { submitWithReconciliation } from '../../lib/submissions'
import { Frame } from './Frame'
import { compatible, inspect } from './Setup'

const transport = getSharedTransport()
const labels = { queued: '等待执行机领取', working: 'Agent 正在核对清单', waiting: '需要处理', done: '已完成', failed: '本次执行失败', cancelled: '已取消' }

export function FirstTask({ example, workspace, pause, go, finish }: {
  example: string, workspace: string, pause: () => void, go: (step: number) => void, finish: (id?: string) => void
}) {
  const key = 'pivot.review.' + workspace
  const [id, change] = useState(() => {
    try { return browserPreferences.read(key) || '' } catch { return '' }
  })
  const [task, set] = useState<WorkItemDto>()
  const [error, warn] = useState('')
  const [attempt, retry] = useState(0)
  const [busy, wait] = useState(false)
  const [report, read] = useState('')
  const [gap, need] = useState(0)
  const [missing, lost] = useState(false)
  const [rejected, reject] = useState(false)
  const done = task?.state === 'done' && task.active_job?.job_state === 'done' && !!task.active_job.worker_id
  const terminal = task && ['failed','cancelled','done'].includes(task.state)
  const persist = (value: string) => {
    try {
      if (value) browserPreferences.write(key, value)
      else browserPreferences.remove(key)
    } catch { /* Keep the request id in memory if storage is disabled. */ }
  }
  const remember = (value: string) => {
    persist(value)
    reject(false)
    change(value)
    set(undefined)
    read('')
    warn('')
    lost(false)
  }
  useEffect(() => {
    let active = true, timer: number
    const started = Date.now()
    async function poll() {
      try {
        if (!id) {
          const facts = await inspect()
          if (active) need(!compatible(facts) ? 3 : !facts.ready ? 5 : 0)
          return
        }
        const snap = await transport.fetchSnapshot()
        if (!active) return
        const message = snap.messages.find(m => m.client_message_id === id)
        const item = message?.turn_id && snap.tasks.find(t => t.created_by_turn === message.turn_id)
        if (item) {
          set(item)
          if (['done', 'failed', 'cancelled'].includes(item.state)) return
        } else if (!message || !['pending', 'processing'].includes(message.status)) {
          lost(!message)
          reject(!!message)
          warn(!message ? '未找到提交记录。可用原编号重新确认，不会重复派发。' : '主脑没有派发任务。请检查模型、在线状态后重试。')
          return
        }
        if (Date.now() - started > 210000) {
          warn('还没有收到最终状态。可以继续检查，或稍后在工作台查看。')
          return
        }
        timer = window.setTimeout(poll, 1500)
      } catch { if (active) warn('连接中断，请检查网络后重试。') }
    }
    void poll()
    return () => { active = false; clearTimeout(timer) }
  }, [id, attempt])
  async function run() {
    if (busy) return
    wait(true)
    warn('')
    let client = id
    try {
      const facts = await inspect()
      if (facts.example !== example) { warn('示例已更新，请刷新后重试。'); return }
      if (!compatible(facts) || !facts.ready) { need(!compatible(facts) ? 3 : 5); return }
      client ||= 'text_review_' + requestUuid()
      persist(client)
      need(0)
      await submitWithReconciliation(transport, { client_message_id: client, text: example, task_ref: null, attachments: [] })
      remember(client)
      retry(v => v + 1)
    } catch {
      if (client) { change(client); lost(true); warn('暂时无法确认是否提交，重试将核对原记录。') }
      else warn('无法检查配置，请重试。')
    }
    finally { wait(false) }
  }
  async function openReport() {
    const file = task?.artifacts.find(a => a.kind === 'report')
    if (!file) return
    try { read(new TextDecoder().decode(await transport.fetchArtifact(file.sha256))) }
    catch { warn('无法读取报告，请重试或打开任务详情。') }
  }
  const failed = rejected || (terminal && !done)
  return <Frame step={7} back={() => go(6)} pause={pause}>
    <div className="pv-step pv-first-task" data-state={task?.state ?? (id ? 'pending' : 'idle')}>
      <div className="pv-symbol">{done ? <Check size={24} aria-hidden="true" /> : <FileText size={24} aria-hidden="true" />}</div>
      <h1 aria-live="polite">{done ? '第一份报告到了' : id ? task ? labels[task.state] : missing || rejected ? '尚未派发' : '主脑正在理解需求' : '第一次派发任务'}</h1>
      {!report && <p className="pv-task-example">{example}</p>}
      {!id && <small className="pv-help">主脑提炼要求，Claude Code 只处理这段示例文字。会使用模型额度，任务和报告保留在工作台。执行中可以取消。</small>}
      {id && <ol className="pv-track">{['主脑理解', '任务派发', 'Agent 执行', '收到报告'].map((name, i) =>
        <li key={name} data-on={!![task, task, task?.active_job?.worker_id, done][i]}>{name}</li>)}</ol>}
      {task && !done && task.blocker && <p className="pv-note">{task.blocker}</p>}
      {error && <p className="pv-error" role="alert">{error}</p>}
      {report && <div className="pv-report" tabIndex={0} aria-label="任务报告">
        <Markdown skipHtml remarkPlugins={[remarkGfm]} disallowedElements={['img', 'a', 'input']} unwrapDisallowed>{report}</Markdown>
      </div>}
      {!!gap && !task && <p className="pv-help">需要{gap === 3 ? '先验证 WorkBuddy 的混元模型' : '先让只读文本助手在线'}，再回来派发。</p>}
      <footer className="pv-footer">
        <button type="button" onClick={() => task ? finish(task.id) : pause()}>{task ? '查看任务详情' : '先去工作台'}</button>
        {done ? !report && task?.artifacts.some(a => a.kind === 'report')
          ? <button type="button" className="pv-primary" onClick={() => void openReport()}>查看完整报告</button>
          : <button type="button" className="pv-primary" onClick={() => finish()}>完成引导</button>
          : failed ? <button type="button" onClick={() => { remember(''); retry(v => v + 1) }}><RefreshCw size={16} aria-hidden="true" />重新准备</button>
          : gap ? <button type="button" className="pv-primary" onClick={() => go(gap)}>返回配置</button>
          : missing ? <button type="button" className="pv-primary" disabled={busy} aria-busy={busy} onClick={() => void run()}>按原编号重试</button>
          : !id ? <button type="button" className="pv-primary" disabled={busy} aria-busy={busy} onClick={() => void run()}><Send size={16} aria-hidden="true" />{busy ? '正在发送…' : '发送给主脑'}</button>
          : error ? <button type="button" onClick={() => { warn(''); retry(v => v + 1) }}>重新检查</button>
          : task && <button type="button" className="pv-quiet" onClick={() => void transport.cancelWorkItem(task.id, requestUuid()).catch(() => warn('取消失败，请检查任务状态。'))}><X size={16} aria-hidden="true" />取消任务</button>}
      </footer>
      {done && <button type="button" className="pv-skip" onClick={() => remember('')}>再试一次</button>}
    </div>
  </Frame>
}
