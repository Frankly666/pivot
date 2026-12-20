import { useEffect, useRef, useState } from 'react'
import { FileText, LoaderCircle, X } from 'lucide-react'
import { importedWorkflow, type ImportedWorkflow } from '../../contracts/workflow'
import type { KernelTransport } from '../../lib/transport'
import { PageNotice, StatusDot } from '../shared/PluginPage'
import { EXAMPLE_WORKFLOW, readWorkflow, workflowError } from './workflowFile'

export function WorkflowDetails({ entry }: { entry: ImportedWorkflow }) {
  return <div className="pl-details">
    <dl>
      <dt>格式</dt><dd>{entry.apiVersion}</dd>
      <dt>标识与版本</dt><dd>{entry.name} · {entry.version}</dd>
      <dt>说明</dt><dd>{entry.summary || '无'}</dd>
      <dt>适用场景</dt><dd>{entry.when_to_use || '无'}</dd>
      <dt>权限</dt><dd>只读 · {entry.access}</dd>
      <dt>执行器</dt><dd>{entry.runner.executor} · {entry.runner.model}</dd>
      <dt>节点要求</dt><dd>{entry.requires.join('、') || '无额外要求'} · 超时 {entry.runner.timeout_s} 秒</dd>
      <dt>输入</dt><dd>{'goal' in entry.inputs ? 'goal · 必填文本' : '无'}</dd>
      <dt>输出与展示</dt><dd>{entry.outputs.join('、')} · {entry.ui.renderer}</dd>
      <dt>附加操作</dt><dd>无技能、后续任务或推荐项</dd>
      <dt>SHA-256</dt><dd><code>{entry.sha256}</code></dd>
    </dl>
    <strong>协调提示词</strong>
    <pre tabIndex={0} aria-label="协调提示词">{entry.coordination.prompt || '未设置'}</pre>
  </div>
}

export function WorkflowReview({ api, imported, onClose, onImported }: {
  api: KernelTransport
  imported: readonly ImportedWorkflow[]
  onClose: () => void
  onImported: (entry: ImportedWorkflow) => void
}) {
  const [manifest, setManifest] = useState('')
  const [preview, setPreview] = useState<ImportedWorkflow>()
  const [approved, setApproved] = useState(false)
  const [pending, setPending] = useState<'reading' | 'checking' | 'saving'>()
  const [error, setError] = useState('')
  const request = useRef<AbortController | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const title = useRef<HTMLHeadingElement>(null)
  const review = useRef<HTMLHeadingElement>(null)
  const alert = useRef<HTMLDivElement>(null)
  useEffect(() => {
    title.current?.focus()
    return () => { request.current?.abort() }
  }, [])
  useEffect(() => {
    if (error) alert.current?.focus()
    else if (preview) review.current?.focus()
  }, [preview, error])

  async function choose(file: File) {
    if (request.current) return
    const task = new AbortController()
    request.current = task
    setManifest('')
    setPreview(undefined)
    setApproved(false)
    setError('')
    setPending('reading')
    try {
      const text = await readWorkflow(file)
      if (!task.signal.aborted) setManifest(text)
    } catch (error) {
      if (!task.signal.aborted) setError(error instanceof Error ? error.message : '无法读取文件。')
    } finally {
      request.current = null
      setPending(undefined)
    }
  }

  async function submit() {
    if (request.current || !manifest || (preview && !approved)) return
    const task = new AbortController()
    request.current = task
    const saving = Boolean(preview)
    const timeout = window.setTimeout(() => task.abort('timeout'), 15_000)
    setPending(saving ? 'saving' : 'checking')
    setError('')
    try {
      const result = preview
        ? await api.importWorkflow(manifest, preview.sha256, task.signal)
        : await api.previewWorkflow(manifest, task.signal)
      if (task.signal.aborted) return
      const response = importedWorkflow.safeParse(result)
      if (!response.success) {
        setError(saving ? '导入结果无法核对。请先返回目录重新读取。' : '预览不完整或超出只读支持范围，已阻止确认。')
        return
      }
      const entry = response.data
      if (preview) {
        if (JSON.stringify(entry) !== JSON.stringify(preview)) {
          setError('导入结果与预览不一致。请先返回目录核对。')
          return
        }
        onImported(entry)
        return
      }
      const known = imported.find(row => row.name === entry.name)
      if (known) {
        setError(known.sha256 === entry.sha256 ? '该清单已导入，无需重复导入。' : '已导入同名清单，不会覆盖。请更换标识。')
        return
      }
      setPreview(entry)
    } catch (cause) {
      if (!task.signal.aborted || task.signal.reason === 'timeout') setError(workflowError(cause, saving))
    } finally {
      window.clearTimeout(timeout)
      if (saving) setPreview(undefined)
      setApproved(false)
      request.current = null
      setPending(undefined)
    }
  }

  const busy = Boolean(pending)
  const fileState = manifest ? 'ok' : pending === 'reading' ? 'accent' : 'neutral'
  return <section className="pl-import" data-workflow-review="" aria-busy={busy}
    onKeyDown={e => { if (e.key === 'Escape' && !pending && !e.nativeEvent.isComposing) onClose() }}>
    <div className="pl-heading">
      <h2 ref={title} tabIndex={-1}>导入工作流</h2>
      <button className="p2p-btn p2p-btn--ghost p2p-btn--icon pl-action pl-icon" type="button" onClick={onClose}
        disabled={busy} aria-label="关闭导入"><X size={16} aria-hidden /></button>
    </div>
    <p className="pl-import__intro">仅接受单个 UTF-8 编码的 <code>plugin.yaml</code>，最大 16 KiB。请勿包含密钥。预览会将清单发送到本机控制服务，不执行任务。</p>
    <details className="pl-guide">
      <summary>支持哪些工作流？</summary>
      <div className="pl-guide__body">
        <p>仅限 pivot.plugin/v1 只读报告，使用 Claude Code 和混元 4 标准版或快速版，执行超时 10–7200 秒。节点要求可留空或指定 Linux。可不设输入；如声明输入，只支持必填文本 goal。</p>
        <p>标识由 2–40 位小写字母、数字或短横线组成，以字母开头。摘要、适用场景和提示词分别不超过 40、60、480 字，限单行文字。</p>
        <p>不接受脚本、压缩包、额外技能、自动后续任务或自定义界面。导入后仅保存在主人的私有目录，不能直接派发。</p>
        <a download="plugin.yaml" href={`data:text/plain;charset=utf-8,${encodeURIComponent(EXAMPLE_WORKFLOW)}`}>
          下载只读示例 · plugin.yaml
        </a>
      </div>
    </details>
    <input hidden ref={fileInput} aria-label="选择 plugin.yaml" type="file" accept=".yaml,application/yaml,text/yaml"
      onChange={e => {
        const file = e.currentTarget.files?.[0]
        e.currentTarget.value = ''
        if (file) void choose(file)
      }} />
    <div className="pl-file">
      <button type="button" className="p2p-btn pl-action" disabled={busy} onClick={() => fileInput.current?.click()}>
        {pending === 'reading' ? <LoaderCircle size={16} className="p2p-spin" aria-hidden />
          : <FileText size={16} aria-hidden />}
        {manifest ? '重新选择' : '选择文件'}
      </button>
      <StatusDot tone={fileState}>{manifest ? 'plugin.yaml' : pending === 'reading' ? '正在读取…' : '未选择文件'}</StatusDot>
    </div>
    {manifest && <details className="pl-guide">
      <summary>查看文件原文</summary>
      <pre tabIndex={0} aria-label="清单原文">{manifest}</pre>
    </details>}
    {preview && <>
      <h3 ref={review} tabIndex={-1}>核对工作流</h3>
      <p>预览有效期为 10 分钟，服务重启后需重新预览。</p>
      <WorkflowDetails entry={preview} />
      <label className="pl-check">
        <input type="checkbox" checked={approved} disabled={busy} onChange={e => setApproved(e.target.checked)} />
        我已核对清单来源、权限和提示词。
      </label>
    </>}
    <p className="pl-import__note">确认后仅保存清单，状态为「已导入 · 未启用」。不会加载到任务路由或自动运行。</p>
    {error && <PageNotice ref={alert} tone="danger" role="alert" className="pl-error" tabIndex={-1}>{error}</PageNotice>}
    <footer>
      <button type="button" className="p2p-btn pl-action" onClick={onClose} disabled={busy}>返回目录</button>
      <button type="button" className="p2p-btn p2p-btn--primary pl-action pl-primary"
        disabled={busy || !manifest || Boolean(preview && !approved)} onClick={() => void submit()}>
        {pending && <LoaderCircle size={16} className="p2p-spin" aria-hidden />}
        {pending === 'checking' ? '正在预览…' : pending === 'saving' ? '正在导入…' : preview ? '确认导入' : '预览工作流'}
      </button>
    </footer>
  </section>
}
