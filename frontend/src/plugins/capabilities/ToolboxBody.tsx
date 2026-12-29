import { useEffect, useRef, type RefObject, type ReactNode } from 'react'
import { LoaderCircle } from 'lucide-react'
import type { ToolboxDraft, ToolboxSource } from '../../contracts/toolbox'
import { PageNotice, PluginState } from '../shared/PluginPage'
import { ToolboxImportPanel } from './ToolboxImportPanel'

export interface ToolboxBodyProps {
  readonly stage: 'edit' | 'preview' | 'library' | 'saved' | 'publish' | 'published'
  readonly command: boolean
  readonly sheet: boolean
  readonly cloud: boolean
  readonly busy: string
  readonly error: string
  readonly library?: { readonly rejected: number; readonly rows: readonly ToolboxDraft[] }
  readonly libraryLoading: boolean
  readonly libraryError: boolean
  readonly source: ToolboxSource
  readonly skill: boolean
  readonly needsIdentity: boolean
  readonly entry?: ToolboxDraft
  readonly approved: boolean
  readonly file: RefObject<HTMLInputElement | null>
  readonly templates: ReactNode
  readonly onEdit: (next: ToolboxSource) => void
  readonly onReadFile: (file: File) => void
  readonly onError: (message: string) => void
  readonly onLoad: () => void
  readonly onOpenEntry: (entry: ToolboxDraft) => void
  readonly onApprove: (value: boolean) => void
}

export function ToolboxBody(props: ToolboxBodyProps) {
  const alert = useRef<HTMLParagraphElement>(null)
  const { stage, command, sheet, cloud, busy, error, library, libraryLoading, libraryError, source, skill,
    needsIdentity, entry, approved, file, templates, onEdit, onReadFile, onError, onLoad, onOpenEntry, onApprove } = props
  useEffect(() => { if (error) alert.current?.focus() }, [error])
  return <div className="tb-body" key={stage}>
    {stage === 'library' && <>
      <p>仅主人可见。草稿不会启用、连接服务或自动加载到任务中。</p>
      {library && library.rejected > 0 && <PageNotice tone="wait" role="status">有 {library.rejected} 份草稿无法核对，未显示。</PageNotice>}
      {libraryLoading && <PluginState compact variant="loading" title={busy} />}
      {libraryError && <PluginState compact variant="error" title="私有草稿读取失败" description={error} onRetry={onLoad} retryLabel="重新读取" />}
      {library && !library.rejected && !library.rows.length && <PluginState compact variant="empty" title="还没有私有草稿" description="可导入文件，或在任务对话中输入 /skill。" />}
      {library?.rows.map(row => <button type="button" className="p2p-btn tb-row" key={row.kind + '/' + row.slug} onClick={() => onOpenEntry(row)}>
        <span className="tb-row__main">{row.name}<small>{row.kind === 'skill' ? '技能' : 'HTTPS MCP'} · {row.slug}</small></span><span className="tb-row__action">查看</span>
      </button>)}
      {error && library && <PageNotice tone="danger" role="alert" action={<button type="button" className="p2p-btn" disabled={!!busy} onClick={onLoad}>重新读取</button>}>{error}</PageNotice>}
    </>}
    {stage === 'edit' && <ToolboxImportPanel command={command} sheet={sheet} cloud={cloud} busy={!!busy} source={source} skill={skill}
      needsIdentity={needsIdentity} file={file} templates={templates} onEdit={onEdit} onError={onError} onReadFile={onReadFile} />}
    {stage !== 'edit' && stage !== 'library' && entry && <>
      {!sheet && <div className="tb-meta"><strong>{entry.name}</strong><small>{entry.kind === 'skill' ? '只读技能' : 'HTTPS MCP'} · {entry.slug}</small>{entry.summary && <p>{entry.summary}</p>}</div>}
      {cloud && source.name && source.name !== entry.name && <p>云端以规范化标识「{entry.name}」作为能力名称；正文保持原样。</p>}
      {(!sheet || stage === 'preview') && <pre tabIndex={0} aria-label="完整定义">{entry.content}</pre>}
      {stage === 'preview' && <p>{sheet ? '仅自己可见，不会启用。' : '预览有效期为 10 分钟。仅保存到主人的私有草稿，不加入工作区，不会连接服务或启用技能。'}</p>}
      {stage === 'saved' && <p role="status">{sheet ? '在「插件 → 技能与工具 → 私有草稿」查看。' : entry.kind === 'skill' ? '当前是私有草稿。另行确认后才会在工作区新增技能。' : '仅供主人审核的私有配置。未连接服务，不能启用或派给任务。'}</p>}
      {stage === 'publish' && <p>将新增一份整个工作区都能看到的只读技能。保持停用，不自动装配，不更改当前任务，也不覆盖同名技能。</p>}
      {stage === 'published' && <p role="status">{cloud ? '工作区技能已新增。要用于后续任务，请在「工具与技能 → 工作区」中明确启用。自动装配仍关闭。' : '工作区技能已新增。要用于后续任务，请在「插件 → 技能与工具」中启用。自动装配仍关闭。'}</p>}
      {(stage === 'preview' || stage === 'publish') && <label className="tb-check"><input type="checkbox" checked={approved} disabled={!!busy} onChange={event => onApprove(event.target.checked)} />
        {sheet ? '已核对来源和全文，确认无敏感信息' : stage === 'preview' ? '已核对来源和完整内容，确认不含敏感信息。' : '同意将此技能共享给整个工作区。'}</label>}
    </>}
    {busy && !libraryLoading && <p role="status" className="tb-busy"><LoaderCircle size={16} className="p2p-spin" aria-hidden />{busy}</p>}
    {error && !libraryError && <p role="alert" tabIndex={-1} ref={alert} className="tb-error p2p-notice p2p-notice--danger">{error}</p>}
  </div>
}
