import { createElement, lazy, Suspense, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { ChevronDown, FileText, List, X } from 'lucide-react'
import type { GitFileBody, GitFileEntry, GitSnapshot } from '../../contracts/gitEvidence'
import { getAppearanceMode, resolveAppearance, subscribeAppearance } from '../../lib/appearance'
import { TaskGitCounts, type GitLineCounts } from './TaskGitCounts'
import { SurfacePlaceholder } from '../../ui/SurfacePlaceholder'
import './taskGitEvidence.css'

const Diff = lazy(() => import('./TaskGitDiff'))
const status = { added: '新增', modified: '修改', deleted: '删除' } as const
const bidiTag = ['b', 'di'].join('')

function pathParts(path: string) {
  const slash = path.lastIndexOf('/')
  return { name: path.slice(slash + 1), parent: slash < 0 ? '' : path.slice(0, slash) }
}

function snapshotTotals(snapshot: GitSnapshot): GitLineCounts | null {
  if (!snapshot.files.length || snapshot.omitted_paths.length) return null
  let added = 0
  let deleted = 0
  for (const file of snapshot.files) {
    if (!file.line_counts) return null
    added += file.line_counts.added
    deleted += file.line_counts.deleted
  }
  return { added, deleted }
}

function GitFileRow({ file, selected, open }: {
  file: GitFileEntry
  selected?: boolean
  open: (target: HTMLElement) => void
}) {
  const { name, parent } = pathParts(file.path)
  const counts = file.line_counts
  const summary = counts ? `新增 ${counts.added} 行，删除 ${counts.deleted} 行` : '未统计'
  return <button type="button" className="task-git-file" title={file.path} aria-current={selected || undefined}
    data-git-status={file.status}
    aria-description={`${file.path} · ${status[file.status]} · ${summary}`} onClick={event => open(event.currentTarget)}>
    <FileText size={16} aria-hidden className="task-git-file-icon" />
    <span className="task-git-file-name">{createElement(bidiTag, { dir: 'ltr' }, name)}</span>
    <span className="task-git-file-path">{parent}</span>
    <span className="task-git-file-status" data-status={file.status}><i aria-hidden="true" />{status[file.status]}</span>
    <span className="task-git-count-slot">{counts ? <TaskGitCounts counts={counts} /> : '未统计'}</span>
  </button>
}

export function TaskGitFiles({ rows, onOpen }: {
  rows: readonly GitSnapshot[]
  onOpen: (snapshot: GitSnapshot, file: GitFileEntry, trigger: HTMLElement) => void
}) {
  if (!rows.length) return null
  return <section aria-label="代码改动" data-task-git-files="">
    {rows.map(row => {
      const totals = snapshotTotals(row)
      return row.files.length ? <details key={row.id} className="task-git-result">
      <summary title={`第 ${row.iteration} 轮 · 第 ${row.attempt} 次执行 · 仅已核路径`}>
        <FileText size={16} aria-hidden className="task-git-result__icon" />
        <span>{row.files.length} 个文件有改动</span>
        {totals && <TaskGitCounts counts={totals} />}
        <ChevronDown size={16} aria-hidden />
      </summary>
      <div className="task-git-file-list">
        {row.files.map(file => <GitFileRow file={file} key={file.id} open={target => onOpen(row, file, target)} />)}
        <small>第 {row.iteration} 轮 · 第 {row.attempt} 次执行
          {!!row.omitted_paths.length && ` · ${row.omitted_paths.length} 个路径未收录，此处不是全仓结果。`}</small>
      </div>
    </details> : <small key={row.id} className="task-git-note">第 {row.iteration} 轮 · {row.omitted_paths.length
        ? `无可显示改动，${row.omitted_paths.length} 个路径未收录。` : '已核路径无改动。'}</small>})}
  </section>
}

export function TaskGitPreview({ snapshot, file, body, failed, onOpenFile, close, retry }: {
  snapshot: GitSnapshot
  file: GitFileEntry
  body?: GitFileBody
  failed?: boolean
  onOpenFile?: (file: GitFileEntry) => void
  close: () => void
  retry: () => void
}) {
  const [selected, select] = useState<'file' | 'diff'>('diff')
  const [wrap, setWrap] = useState(true)
  const [filesOpen, setFilesOpen] = useState(false)
  const [lineCounts, setLineCounts] = useState<GitLineCounts | null>(null)
  const pathHeading = useRef<HTMLHeadingElement>(null)
  const pickerButton = useRef<HTMLButtonElement>(null)
  useEffect(() => pathHeading.current?.focus({ preventScroll: true }), [])
  const scheme = useSyncExternalStore(subscribeAppearance, () => resolveAppearance(getAppearanceMode()), () => 'light' as const)
  const { name, parent } = pathParts(file.path)
  const counts = body ? lineCounts : null
  const completeSingleFile = snapshot.files.length === 1 && snapshot.omitted_paths.length === 0
  const totals = snapshotTotals(snapshot) ?? (completeSingleFile ? counts : null)
  return <div className="task-git-preview" data-task-git-preview="" data-orca-chat="" data-native-chat-scheme={scheme}
    onKeyDown={event => {
      if (event.key !== 'Escape' || !filesOpen) return
      event.preventDefault()
      event.stopPropagation()
      setFilesOpen(false)
      pickerButton.current?.focus({ preventScroll: true })
    }}>
    <header className="task-git-banner">
      <button className="task-git-close" type="button" onClick={close} aria-label="关闭改动预览" title="关闭改动预览"><X size={16} aria-hidden /></button>
      <div className="task-git-banner-title">
        <h2>{snapshot.files.length} 个文件有改动</h2>
        {totals ? <TaskGitCounts counts={totals} /> : <small>只读 · 已核路径</small>}
      </div>
      {onOpenFile && snapshot.files.length > 1
        ? <button ref={pickerButton} className="task-git-file-picker" type="button" aria-label="查看已核文件列表"
          aria-expanded={filesOpen} aria-controls="task-git-picker" onClick={() => setFilesOpen(value => !value)}><List size={16} aria-hidden /></button>
        : <span aria-hidden />}
    </header>
    {filesOpen && onOpenFile && <div id="task-git-picker" className="task-git-picker-panel task-git-file-list" role="group" aria-label="已核文件">
      {snapshot.files.map(entry => <GitFileRow key={entry.id} file={entry} selected={entry.id === file.id}
        open={() => {
          if (entry.id !== file.id) { onOpenFile(entry); return }
          setFilesOpen(false)
          pickerButton.current?.focus({ preventScroll: true })
        }} />)}
    </div>}
    <div className="task-git-filehead">
      <div className="task-git-filehead-title">
        <h3 ref={pathHeading} tabIndex={-1} title={file.path} aria-label={file.path}>{name}</h3>
        {parent && <small className="task-git-file-path" title={file.path}>{parent}</small>}
      </div>
      {counts && <TaskGitCounts counts={counts} />}
    </div>
    <p className="task-git-provenance" title={snapshot.sha256}>{status[file.status]} · 第 {snapshot.iteration} 轮 / 第 {snapshot.attempt} 次执行
      {snapshot.omitted_paths.length > 0 && ` · ${snapshot.omitted_paths.length} 个路径未收录`}
      {totals && ' · 只读'}
      {selected === 'file' && body && (body.after === null ? ' · 删除前版本' : ' · 本次结果')}</p>
    {body ? <>
      <div className="task-git-controls">
        <div role="group" aria-label="文件显示方式">
          <button type="button" aria-pressed={selected === 'diff'} onClick={() => select('diff')}>改动</button>
          <button type="button" aria-pressed={selected === 'file'} onClick={() => select('file')}>查看文件</button>
        </div>
        <button type="button" className="task-git-wrap" aria-pressed={wrap} onClick={() => setWrap(value => !value)}>代码折行</button>
      </div>
      <div className="task-git-source" data-code-overflow={wrap ? 'wrap' : 'scroll'} role="region" tabIndex={0}
        aria-label={selected === 'diff' ? '代码改动' : '文件内容'}>
        <Suspense fallback={<SurfacePlaceholder variant="compact" label="正在加载代码预览…" />}>
          <Diff file={body} selected={selected} wrap={wrap} onCounts={setLineCounts} />
        </Suspense>
      </div>
    </> : failed ? <p className="pivot-warning task-git-status is-error" role="alert">读取文件失败。<button type="button" onClick={retry}>重试</button></p>
      : <p className="pivot-warning task-git-status" role="status">正在读取本次改动…</p>}
  </div>
}
