import { displaySummary, cleanMarkdownSnippet } from './summaryText'
import { RENDERERS, resolveArtifactRenderer } from '../../registry/renderers'
import { Suspense, useEffect, useId, useMemo, useRef, useState } from 'react'
import { AlertTriangle, Check, ChevronDown, Download, FileText, Monitor, Paperclip } from 'lucide-react'
import type { ArtifactDto, CardAction, CardActionRequest, GateDto, PluginCatalogDto, TaskEventDto, WorkerNodeDto, WorkItemDto } from '../../contracts/api'
import { Markdown } from '../../lib/markdown'
import type { KernelTransport } from '../../lib/transport'
import { isKernelActionId, kernelGateAction } from '../../lib/cardActionRunner'
import { uid } from '../../lib/ids'
import { closeDetails, fileRecords, TaskEvidence, type DetailState } from './EventEvidence'
import { nodeHint } from './taskFlowModel'
import { SurfacePlaceholder } from '../../ui/SurfacePlaceholder'
import { isPlainEnterSubmit } from './keyboardIntent'
import './taskBrief.css'

export function Report({ file, transport }: { file: ArtifactDto; transport: KernelTransport }) {
  const [open, setOpen] = useState(false)
  const preview = useId()
  const row = useRef<HTMLDivElement>(null)
  const href = transport.resolveHref('/api/v1/user/artifacts/' + encodeURIComponent(file.sha256))
  const Renderer = resolveArtifactRenderer(file.kind)
  const canPreview = Object.hasOwn(RENDERERS, file.kind)
  const title = file.title || (canPreview ? '报告' : file.kind)
  useEffect(() => {
    // Bring the preview into the brief's own scrollport without moving the conversation.
    const body = row.current?.closest('.pivot-brief-body')
    if (open && body && row.current) {
      body.scrollTop += row.current.getBoundingClientRect().top - body.getBoundingClientRect().top
    }
  }, [open])
  return <div ref={row} className="task-report" data-report-open={open || undefined}>
    <div className="pivot-file">
      <span className="pivot-file__icon" aria-hidden="true"><FileText size={16} /></span>
      {canPreview
        ? <button type="button" className="pivot-file-name" aria-expanded={open} aria-controls={preview}
            title={title} onClick={() => setOpen(!open)}>
            <span className="pivot-file__title">{title}</span>
            <ChevronDown size={16} aria-hidden className="pivot-file__chevron" />
          </button>
        : <span className="pivot-file-name" title={title}><span className="pivot-file__title">{title}</span></span>}
      <a className="pivot-file-dl" aria-label={'下载 ' + title} download={file.title || file.sha256} href={href}>
        <Download size={16} aria-hidden /><span>下载</span>
      </a>
    </div>
    <div id={preview} className="task-report__preview" hidden={!open}>
      {open && <div className="pivot-report"><Suspense fallback={<SurfacePlaceholder variant="compact" label="正在加载预览…" />}>
        <Renderer artifact={file} href={href} transport={transport} />
      </Suspense></div>}
    </div>
  </div>
}

interface BriefProps {
  events?: readonly TaskEventDto[]
  detailState?: DetailState
  paused?: boolean
  taskStatus?: string
  resultInChat?: boolean
  item: WorkItemDto
  gates: readonly GateDto[]
  transport: KernelTransport
  connected: boolean
  plugin?: PluginCatalogDto
  workers?: readonly WorkerNodeDto[]
  gateOverlayActive?: boolean
  onOpenExecutors?: () => void
  onAction?: (request: CardActionRequest) => Promise<void>
}

export const taskStateLabels = { queued: '排队中', working: '执行中', waiting: '等待中', done: '已完成', failed: '执行失败', cancelled: '已取消' }

export function TaskBrief({ item, taskStatus, events = [], detailState = 'ready', paused, resultInChat = false, gates, transport, connected, plugin, workers = [], gateOverlayActive = false, onOpenExecutors, onAction }: BriefProps) {
  const state = !connected && detailState === 'ready' ? 'stale' : detailState
  const records = useMemo(() => state === 'failed' || state === 'loading' ? [] : fileRecords(events), [state, events])
  const [selected, select] = useState<string | null>(null)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<{ text: string; error?: boolean }>()
  const brief = useRef<HTMLDetailsElement>(null)
  const title = useRef<HTMLElement>(null)
  const composing = useRef(false)
  const [clipped, setClipped] = useState(false)
  const attempt = useRef<{ key: string; id: string } | null>(null)
  const openGates = gates.filter(gate => gate.session_id === item.session_id && gate.task_id === item.id && gate.state === 'open')
  const actions = (item.actions ?? []).filter(action => {
    if (!isKernelActionId(action.id) || action.id.startsWith('followup:')) return false
    const gate = kernelGateAction(action.id)
    if (gateOverlayActive && gate) return false
    return !gate || openGates.some(g => g.id === gate.gateId)
  })
  const current = actions.find((action) => action.id === selected)
  const questions = gateOverlayActive ? [] : openGates.map((gate) => gate.payload.question).filter((q): q is string => typeof q === 'string' && q !== item.blocker)
  const requirements = item.state === 'queued' && plugin && !item.blocker && !openGates.length &&
    item.phase !== 'dependency' && item.phase !== 'planning' && (!item.active_job || item.active_job.job_state === 'pending')
  const needsWorker = requirements && connected && !paused && item.active_job?.job_state === 'pending'
  const needsReview = gateOverlayActive
    ? item.state === 'failed' || Boolean(needsWorker)
    : item.state === 'waiting' || item.state === 'failed' || Boolean(item.blocker || needsWorker)
      || openGates.length > 0 || actions.some(action => kernelGateAction(action.id))
  const gateIds = openGates.map(gate => gate.id).join(':')
  useEffect(() => {
    // Reopen for new decisions/errors, not for every streamed event after a manual collapse.
    if (!brief.current || !(needsReview || notice?.error)) return
    brief.current.open = true
    const body = brief.current.querySelector('.pivot-brief-body')
    if (body) body.scrollTop = 0
  }, [needsReview, gateIds, item.blocker, notice])
  useEffect(() => {
    const node = title.current
    if (!node) return
    const measure = () => setClipped(node.scrollWidth > node.clientWidth)
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    return () => observer.disconnect()
  }, [item.goal])
  function confirmation(action: CardAction) {
    if (action.confirm) return action.confirm
    if (item.access === 'external' && kernelGateAction(action.id)?.decision === 'approve') {
      return '批准后，执行节点可以执行这项外部操作。确认继续？'
    }
    return action.tone === 'danger' ? '确认' + action.label + '？' : ''
  }
  async function run(action: CardAction) {
    if (!onAction || busy || !connected) return
    setNotice(undefined)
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
      setNotice({ text: '已提交' })
    } catch (error) {
      setNotice({ error: true, text: error instanceof Error ? error.message : '提交失败，请重试' })
    } finally { setBusy(false) }
  }
  const blocked = gateOverlayActive ? false : Boolean(item.blocker || questions.length)
  const disabledReason = (disabled: boolean) => disabled ? (!connected ? '当前未连接，无法提交' : busy ? '正在提交，请稍候' : undefined) : undefined
  return <details ref={brief} open={needsReview} className="pivot-brief" data-task-brief="" data-brief-state={state} onKeyDown={closeDetails}>
    <summary title={item.goal}>
      <span className="task-heading">
        <strong ref={title}>{item.goal}</strong>
        <span className="task-heading-meta">
          <small className={'pivot-state-pill is-' + item.state}>{taskStatus ?? taskStateLabels[item.state]}</small>
          {item.artifacts.length > 0 && <small className="task-files-count">
            <Paperclip size={16} aria-hidden />{item.artifacts.length} 个文件
          </small>}
          {!item.artifacts.length && records.length > 0 && state === 'ready' &&
            <small className="task-tools-count" aria-label={`工具记录 ${records.length} 条`}>
              <span>工具</span>记录 {records.length} 条
            </small>}
        </span>
      </span>
      <ChevronDown size={16} aria-hidden className="task-brief__chevron" />
    </summary>
    <div className="pivot-brief-body">
      {notice && <p className={'task-notice' + (notice.error ? ' is-error' : ' is-ok')} role={notice.error ? 'alert' : 'status'}>
        {notice.error ? <AlertTriangle size={16} aria-hidden /> : <Check size={16} aria-hidden />}
        <span>{notice.text}</span>
      </p>}
      {requirements &&
        <div className="pivot-requirements" role="region" aria-label="派工要求">
          <span className="pivot-requirements__icon" aria-hidden="true"><Monitor size={16} /></span>
          <div className="pivot-requirements__body">
            {needsWorker && <p>{workers.length ? nodeHint(plugin, workers, Date.now()) : '等待可用节点领取'}</p>}
            <span>执行器 {plugin.executor}{plugin.requires.length ? ' · ' + plugin.requires.join('、') : ''}</span>
          </div>
          {onOpenExecutors && <button type="button" onClick={onOpenExecutors}>查看节点</button>}
        </div>}
      {(item.access === 'external' && item.state === 'waiting') || blocked ? (
        <div className="task-attention" data-tone={blocked ? 'wait' : 'neutral'}>
          {item.access === 'external' && item.state === 'waiting' &&
            <p className="pivot-access">外部操作 · {item.plugin}</p>}
          {item.blocker && <p className="task-attention__text">{displaySummary(item.blocker)}</p>}
          {questions.map((q, i) => <p key={i} className="task-attention__text">{q}</p>)}
        </div>
      ) : null}
      {current && <div className="task-action-entry">
        {confirmation(current) && <p className="task-action-confirm">{confirmation(current)}</p>}
        {current.input && <textarea autoFocus aria-label={current.input.placeholder} placeholder={current.input.placeholder}
          title="Enter 提交 · Shift+Enter 换行" aria-keyshortcuts="Enter"
          className="task-action-input" value={text} disabled={busy}
          onCompositionStart={() => { composing.current = true }}
          onCompositionEnd={() => { composing.current = false }}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Escape' && !event.nativeEvent.isComposing && !composing.current && !busy) {
              event.preventDefault(); event.stopPropagation(); select(null); return
            }
            if (!isPlainEnterSubmit({
              key: event.key,
              shiftKey: event.shiftKey,
              repeat: event.repeat,
              isComposing: event.nativeEvent.isComposing,
              composing: composing.current,
              keyCode: event.keyCode || event.nativeEvent.keyCode,
            })) return
            const blockedAction = busy || !connected || !!(current.input?.required && !text.trim()) ||
              (state !== 'ready' && !!kernelGateAction(current.id))
            if (blockedAction) return
            event.preventDefault()
            void run(current)
          }} />}
      </div>}
      {onAction && actions.length > 0 && <div className="pivot-actions" role="group" aria-label="任务操作">
        {(current ? [current] : actions).map((action) => {
          const disabled = busy || !connected || !!(current?.input?.required && !text.trim()) ||
            (state !== 'ready' && !!kernelGateAction(action.id))
          return <button key={action.id} type="button" data-tone={action.tone}
            disabled={disabled} title={disabledReason(disabled)} aria-busy={busy || undefined}
            onClick={() => void run(action)}>{current ? '确认' : ''}{action.label}</button>
        })}
        {current && <button type="button" className="is-quiet" disabled={busy} onClick={() => select(null)}>返回</button>}
      </div>}
      <TaskEvidence rows={records} state={state} />
      {item.artifacts.length > 0 && <details className="task-reports-fold">
        <summary>{item.artifacts.every(f => f.kind === 'report') ? '过程报告' : '报告与附件'} · {item.artifacts.length}</summary>
        <div className="task-reports" role="group" aria-label="交付文件">
          {item.artifacts.map((file) => <Report key={file.sha256} file={file} transport={transport} />)}
        </div>
      </details>}
      {clipped && <p className="task-full-goal">{item.goal}</p>}
      {!resultInChat && item.latest_result && item.latest_result !== item.blocker && <div className="pivot-result"><Markdown text={cleanMarkdownSnippet(displaySummary(item.latest_result))} /></div>}
      {item.next_action && item.next_action !== item.blocker && item.next_action !== item.latest_result && <p className="task-next-action">下一步 · {displaySummary(item.next_action)}</p>}
      <dl className="task-meta-grid" aria-label="任务元信息">
        <div><dt>轮次</dt><dd>第 {item.iteration} 轮</dd></div>
        <div><dt>能力</dt><dd>{item.plugin}</dd></div>
        <div><dt>权限</dt><dd>{item.access === 'readonly' ? '只读' : item.access === 'worktree' ? '工作区' : '外部操作'}</dd></div>
      </dl>
    </div>
  </details>
}
