import { useEffect, useRef, useState } from 'react'
import { ChevronRight, Download, FileText } from 'lucide-react'
import type { ArtifactDto, CardAction, CardActionRequest, GateDto, PluginCatalogDto, TaskEventDto, WorkerNodeDto, WorkItemDto } from '../../contracts/api'
import { Markdown } from '../../lib/markdown'
import type { KernelTransport } from '../../lib/transport'
import { isKernelActionId, kernelGateAction } from '../../lib/cardActionRunner'
import { uid } from '../../lib/ids'
import { TaskFlow } from './TaskFlow'
import { nodeHint } from './taskFlowModel'

function cleanMarkdownSnippet(raw: string): string {
  let text = raw.trim()
  const ticks = (text.match(/`/g) ?? []).length
  if (ticks % 2 === 1) text += '`'
  const bolds = (text.match(/\*\*/g) ?? []).length
  if (bolds % 2 === 1) text += '**'
  return text
}

function Report({ file, transport }: { file: ArtifactDto; transport: KernelTransport }) {
  const [open, setOpen] = useState(false)
  const [text, setText] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    if (!open || text !== null) return
    const controller = new AbortController()
    setFailed(false)
    void transport.fetchArtifact(file.sha256, controller.signal).then((bytes) => {
      if (!controller.signal.aborted) setText(new TextDecoder().decode(bytes.slice(0, 65536)) +
        (bytes.byteLength > 65536 ? '\n\n仅预览前 64 KB，请下载查看全文。' : ''))
    }).catch(() => { if (!controller.signal.aborted) setFailed(true) })
    return () => controller.abort()
  }, [open, text, file.sha256, transport])
  return <div>
    <div className="pivot-file">
      <FileText size={15} />
      {file.kind === 'report'
        ? <button type="button" className="pivot-file-name" aria-expanded={open} title={file.title || '报告'} onClick={() => setOpen(!open)}>{file.title || '报告'}</button>
        : <span className="pivot-file-name" title={file.title || file.kind}>{file.title || file.kind}</span>}
      <a className="pivot-file-dl" download={file.title || file.sha256} href={transport.resolveHref('/api/v1/user/artifacts/' + encodeURIComponent(file.sha256))}>
        <Download size={13} aria-hidden="true" />
        <span>下载</span>
      </a>
    </div>
    {open && (failed ? <p role="alert">报告读取失败，请收起后重试。</p>
      : text === null ? <p role="status">正在读取报告…</p> : <div className="pivot-report"><Markdown text={text || '报告为空'} /></div>)}
  </div>
}

interface BriefProps {
  item: WorkItemDto
  gates: readonly GateDto[]
  transport: KernelTransport
  connected: boolean
  plugin?: PluginCatalogDto
  events?: readonly TaskEventDto[]
  workers?: readonly WorkerNodeDto[]
  items?: readonly WorkItemDto[]
  onOpenTask?: (item: WorkItemDto) => void
  onOpenExecutors?: () => void
  onAction?: (request: CardActionRequest) => Promise<void>
}

export const taskStateLabels = { queued: '排队中', working: '执行中', waiting: '待你处理', done: '已完成', failed: '执行失败', cancelled: '已中断' }

export function TaskBrief({ item, gates, transport, connected, plugin, events = [], workers = [], items = [], onOpenTask, onOpenExecutors, onAction }: BriefProps) {
  const [selected, select] = useState<string | null>(null)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const attempt = useRef<{ key: string; id: string } | null>(null)
  const actions = (item.actions ?? []).filter((action) => isKernelActionId(action.id))
  const current = actions.find((action) => action.id === selected)
  const questions = gates.filter((gate) => gate.task_id === item.id && gate.state === 'open')
    .map((gate) => gate.payload.question).filter((q): q is string => typeof q === 'string' && q !== item.blocker)
  function confirmation(action: CardAction) {
    if (action.confirm) return action.confirm
    if (item.access === 'external' && kernelGateAction(action.id)?.decision === 'approve') {
      return '批准后，执行节点可以执行这项外部操作。确认继续？'
    }
    return action.tone === 'danger' ? '确认' + action.label + '？' : ''
  }
  async function run(action: CardAction) {
    if (!onAction || busy || !connected) return
    setNotice('')
    if (action !== current && (action.input || confirmation(action))) {
      select(action.id)
      setText('')
      return
    }
    const key = JSON.stringify([action.id, text.trim()])
    if (attempt.current?.key !== key) attempt.current = { key, id: uid('cmd') }
    setBusy(true)
    try {
      await onAction({ action, context: { taskId: item.id, gateId: kernelGateAction(action.id)?.gateId ?? null },
        commandId: attempt.current.id, text: action.input ? text.trim() : undefined })
      attempt.current = null
      select(null)
      setText('')
      setNotice('已提交')
    } catch (error) {
      setNotice(error instanceof Error ? error.message : '提交失败，请重试')
    } finally { setBusy(false) }
  }
  return <details open className="pivot-brief">
    <summary>
      <ChevronRight size={14} />
      <span>{item.goal}</span>
      <small className={`pivot-state-pill is-${item.state}`}>{taskStateLabels[item.state]}</small>
    </summary>
    <div className="pivot-brief-body">
      {item.state === 'queued' && plugin && !item.active_job?.worker_id &&
        <div className="pivot-requirements">
          <p>{workers.length ? nodeHint(plugin, workers, Date.now()) : '等待可用节点领取'}</p>
          <span>执行器 {plugin.executor}{plugin.requires.length ? ' · ' + plugin.requires.join('、') : ''}</span>
          {onOpenExecutors && <button type="button" onClick={onOpenExecutors}>查看节点</button>}
        </div>}
      {item.access === 'external' && item.state === 'waiting' &&
        <p className="pivot-access">外部操作 · {item.plugin}</p>}
      {item.blocker && <p>{item.blocker}</p>}
      {questions.map((q, i) => <p key={i}>{q}</p>)}
      {item.latest_result && <div className="pivot-result"><Markdown text={cleanMarkdownSnippet(item.latest_result)} /></div>}
      {item.next_action && <p>下一步 · {item.next_action}</p>}
      {events.length > 0 && (
        <TaskFlow item={item} events={events} workers={workers} items={items} connected={connected} onOpenTask={onOpenTask} />
      )}
      {item.artifacts.map((file) => <Report key={file.sha256} file={file} transport={transport} />)}
      {current && <div>
        {confirmation(current)}
        {current.input && <textarea autoFocus aria-label={current.input.placeholder} placeholder={current.input.placeholder}
          value={text} disabled={busy} onChange={(event) => setText(event.target.value)} />}
      </div>}
      {onAction && actions.length > 0 && <div className="pivot-actions">
        {(current ? [current] : actions).map((action) => <button key={action.id} type="button" data-tone={action.tone}
          disabled={busy || !connected || !!(current?.input?.required && !text.trim())}
          onClick={() => void run(action)}>{current ? '确认' : ''}{action.label}</button>)}
        {current && <button type="button" disabled={busy} onClick={() => select(null)}>返回</button>}
      </div>}
      {notice && <p role="status">{notice}</p>}
    </div>
  </details>
}
