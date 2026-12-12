import { displaySummary, cleanMarkdownSnippet } from './summaryText'
import { RENDERERS, resolveArtifactRenderer } from '../../registry/renderers'
import { Suspense, useRef, useState } from 'react'
import { ChevronRight, Download, FileText } from 'lucide-react'
import type { ArtifactDto, CardAction, CardActionRequest, GateDto, PluginCatalogDto, WorkerNodeDto, WorkItemDto } from '../../contracts/api'
import { Markdown } from '../../lib/markdown'
import type { KernelTransport } from '../../lib/transport'
import { isKernelActionId, kernelGateAction } from '../../lib/cardActionRunner'
import { uid } from '../../lib/ids'
import { nodeHint } from './taskFlowModel'

export function Report({ file, transport }: { file: ArtifactDto; transport: KernelTransport }) {
  const [open, setOpen] = useState(false)
  const href = transport.resolveHref('/api/v1/user/artifacts/' + encodeURIComponent(file.sha256))
  const Renderer = resolveArtifactRenderer(file.kind)
  return <div>
    <div className="pivot-file">
      <FileText size={15} />
      {Object.hasOwn(RENDERERS, file.kind)
        ? <button type="button" className="pivot-file-name" aria-expanded={open} title={file.title || '报告'} onClick={() => setOpen(!open)}>{file.title || '报告'}</button>
        : <span className="pivot-file-name" title={file.title || file.kind}>{file.title || file.kind}</span>}
      <a className="pivot-file-dl" download={file.title || file.sha256} href={href}>
        <Download size={13} aria-hidden="true" />
        <span>下载</span>
      </a>
    </div>
    {open && <div className="pivot-report"><Suspense fallback={<p role="status">正在加载预览…</p>}>
      <Renderer artifact={file} href={href} transport={transport} />
    </Suspense></div>}
  </div>
}

interface BriefProps {
  resultInChat?: boolean
  item: WorkItemDto
  gates: readonly GateDto[]
  transport: KernelTransport
  connected: boolean
  plugin?: PluginCatalogDto
  workers?: readonly WorkerNodeDto[]
  onOpenExecutors?: () => void
  onAction?: (request: CardActionRequest) => Promise<void>
}

export const taskStateLabels = { queued: '排队中', working: '执行中', waiting: '待你处理', done: '已完成', failed: '执行失败', cancelled: '已中断' }

export function TaskBrief({ item, resultInChat = false, gates, transport, connected, plugin, workers = [], onOpenExecutors, onAction }: BriefProps) {
  const [selected, select] = useState<string | null>(null)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const attempt = useRef<{ key: string; id: string } | null>(null)
  const actions = (item.actions ?? []).filter((action) => !action.id.startsWith('followup:') && isKernelActionId(action.id))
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
      {item.blocker && <p>{displaySummary(item.blocker)}</p>}
      {questions.map((q, i) => <p key={i}>{q}</p>)}
      {!resultInChat && item.latest_result && item.latest_result !== item.blocker && <div className="pivot-result"><Markdown text={cleanMarkdownSnippet(item.latest_result)} /></div>}
      {item.next_action && item.next_action !== item.blocker && item.next_action !== item.latest_result && <p>下一步 · {displaySummary(item.next_action)}</p>}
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
