import { lazy, Suspense, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { ChevronRight, FileText, GitBranch, X } from 'lucide-react'
import type { GitFileBody, GitFileEntry, GitSnapshot } from '../../contracts/gitEvidence'
import { getAppearanceMode, resolveAppearance, subscribeAppearance } from '../../lib/appearance'
import './taskGitEvidence.css'

const Diff = lazy(() => import('./TaskGitDiff'))
const status = { added: '新增', modified: '修改', deleted: '删除' } as const

export function TaskGitFiles({ rows, onOpen }: {
  rows: readonly GitSnapshot[]
  onOpen: (snapshot: GitSnapshot, file: GitFileEntry, trigger: HTMLElement) => void
}) {
  if (!rows.length) return null
  return <section aria-label="代码改动" data-task-git-files="">
    {rows.map(row => row.files.length ? <details key={row.id} className="task-git-result">
      <summary><GitBranch size={15} aria-hidden />
        <span>第 {row.iteration} 轮 · 第 {row.attempt} 次执行 · 已核路径的 {row.files.length} 个改动</span>
        <ChevronRight size={14} aria-hidden />
      </summary>
      {!!row.omitted_paths.length && <small>{row.omitted_paths.length} 个路径未收录，此处不是全仓结果。</small>}
      {row.files.map(file => <button key={file.id} type="button" className="pivot-file task-git-file"
        title={file.path} onClick={event => onOpen(row, file, event.currentTarget)}>
        <FileText size={15} aria-hidden /><code>{file.path}</code><small>{status[file.status]}</small><ChevronRight size={14} aria-hidden />
      </button>)}
    </details> : <small key={row.id} className="task-git-note">第 {row.iteration} 轮 · {row.omitted_paths.length
        ? `无可显示改动，${row.omitted_paths.length} 个路径未收录。` : '已核路径无改动。'}</small>)}
  </section>
}

export function TaskGitPreview({ snapshot, file, body, failed, close, retry }: {
  snapshot: GitSnapshot
  file: GitFileEntry
  body?: GitFileBody
  failed?: boolean
  close: () => void
  retry: () => void
}) {
  const [selected, select] = useState<'file' | 'diff'>('diff')
  const [wrap, setWrap] = useState(true)
  const pathHeading = useRef<HTMLHeadingElement>(null)
  useEffect(() => pathHeading.current?.focus({ preventScroll: true }), [])
  const scheme = useSyncExternalStore(subscribeAppearance, () => resolveAppearance(getAppearanceMode()), () => 'light' as const)
  return <div className="task-git-preview" data-task-git-preview="" data-orca-chat="" data-native-chat-scheme={scheme}>
    <header>
      <h2 ref={pathHeading} tabIndex={-1} title={file.path}><FileText size={15} aria-hidden /><code>{file.path}</code></h2>
      <button className="task-git-close" type="button" onClick={close} aria-label="关闭改动预览" title="关闭改动预览"><X size={16} aria-hidden /></button>
    </header>
    <p className="task-git-provenance" title={snapshot.sha256}>{status[file.status]} · 第 {snapshot.iteration} 轮 / 第 {snapshot.attempt} 次执行
      {' · '}{snapshot.base_sha.slice(0, 8)}{' · 只读'}
      {selected === 'file' && body && (body.after === null ? ' · 删除前版本' : ' · 本次结果')}</p>
    {body ? <>
      <div className="task-git-controls">
        <div role="group" aria-label="文件显示方式">
          <button type="button" aria-pressed={selected === 'diff'} onClick={() => select('diff')}>改动</button>
          <button type="button" aria-pressed={selected === 'file'} onClick={() => select('file')}>查看文件</button>
        </div>
        <button type="button" aria-pressed={wrap} onClick={() => setWrap(value => !value)}>代码折行</button>
      </div>
      <div className="task-git-source" data-code-overflow={wrap ? 'wrap' : 'scroll'} role="region" tabIndex={0}
        aria-label={selected === 'diff' ? '代码改动' : '文件内容'}>
        <Suspense fallback={<p role="status">正在加载代码预览…</p>}><Diff file={body} selected={selected} wrap={wrap} /></Suspense>
      </div>
    </> : failed ? <p className="pivot-warning" role="alert">读取文件失败。<button type="button" onClick={retry}>重试</button></p>
      : <p className="pivot-warning" role="status">正在读取本次改动…</p>}
  </div>
}
