import { useEffect, useId, useRef, useState } from 'react'
import { ChevronRight, RefreshCw, Search, Upload } from 'lucide-react'
import type { ScreenProps } from '../../registry/types'
import { researchShortcut } from '../../registry/contributions'
import type { PluginCatalogDto } from '../../contracts/api'
import { importedWorkflow, registeredCatalog, type ImportedWorkflow } from '../../contracts/workflow'
import { KernelTransport } from '../../lib/transport'
import Capabilities from '../capabilities/Capabilities'
import { WorkflowDetails, WorkflowReview } from './WorkflowReview'
import { workflowError } from './workflowFile'
import './library.css'

const tabs = [
  ['registered', '任务插件'],
  ['private', '已导入'],
  ['capabilities', '技能与工具'],
] as const
type Tab = typeof tabs[number][0]

function accessName(access: string) {
  switch (access) {
    case 'readonly': return '只读'
    case 'worktree': return '工作区写入'
    case 'external': return '外部操作'
    default: return access || '权限未声明'
  }
}

function PluginRows({ items, privateList = false, target }: {
  target?: string
  items: readonly (PluginCatalogDto | ImportedWorkflow)[]
  privateList?: boolean
}) {
  const [query, setQuery] = useState('')
  const requested = useRef<HTMLDetailsElement>(null)
  const focused = useRef(false)
  useEffect(() => {
    const row = requested.current
    if (target && row && !focused.current) {
      focused.current = true
      row.open = true
      row.querySelector('summary')?.focus()
    }
  }, [target])
  const needle = query.trim().toLowerCase()
  const filtered = items.filter(p => [p.name, p.summary, p.when_to_use, p.executor]
    .some(text => text.toLowerCase().includes(needle)))
  if (!items.length) return <p className="pl-empty">{privateList ? '还没有导入工作流。可从上方选择 plugin.yaml。' : '当前没有已注册的任务插件。'}</p>
  return <>
    <label className="pl-search">
      <Search aria-hidden size={16} />
      <input type="search" aria-label="搜索插件" placeholder="搜索名称、用途或执行器" value={query} onChange={e => setQuery(e.target.value)} />
      <span role="status">{filtered.length} 项</span>
    </label>
    <div className="pl-list">
      {!filtered.length && <p className="pl-empty">未找到匹配的插件。</p>}
      {filtered.map(item => <details ref={target === item.name ? requested : undefined} key={item.name} data-workflow={item.name}>
        <summary>
          <span className="pl-info">
            <strong>{item.name}</strong> <code>{item.version}</code>
            <span>{item.summary || item.when_to_use || '暂无说明'}</span>
          </span>
          <span className="pl-access">{privateList ? '未启用' : accessName(item.access)}</span>
          <ChevronRight aria-hidden size={16} />
        </summary>
        {privateList && 'coordination' in item ? <WorkflowDetails entry={item} /> : <div className="pl-details">
          <dl>
            <dt>适用场景</dt><dd>{item.when_to_use || '未指定'}</dd>
            <dt>执行器</dt><dd>{item.executor}</dd>
            <dt>权限</dt><dd>{accessName(item.access)}</dd>
            <dt>节点要求</dt><dd>{item.requires.join('、') || '无额外要求'}</dd>
            <dt>产物</dt><dd>{item.outputs.join('、') || '未声明'}</dd>
            <dt>展示</dt><dd>{item.renderer}</dd>
          </dl>
        </div>}
      </details>)}
    </div>
  </>
}

function Catalog({ api, privateList, importing, closeImport, snapshot, registeredDetail }: {
  registeredDetail?: string
  api: KernelTransport
  privateList: boolean
  importing: boolean
  closeImport: () => void
  snapshot: readonly PluginCatalogDto[]
}) {
  const [runtime, setRuntime] = useState(snapshot)
  // No imported file, prompt or digest is written to the global snapshot or storage.
  const [drafts, setDrafts] = useState<ImportedWorkflow[]>()
  const [saved, setSaved] = useState<Pick<ImportedWorkflow, 'name' | 'sha256'>>()
  const [revision, refresh] = useState(0)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    const timeout = window.setTimeout(() => controller.abort('timeout'), 15_000)
    setBusy(true)
    setError('')
    async function read() {
      try {
        if (privateList) {
          const rows = importedWorkflow.array().parse(await api.importedWorkflows(signal))
          if (!signal.aborted) setDrafts(rows)
        } else {
          const rows = registeredCatalog.parse(await api.registeredPlugins(signal))
          if (!signal.aborted) setRuntime(rows)
        }
      } catch (cause) {
        if (signal.aborted && signal.reason !== 'timeout') return
        setDrafts(undefined)
        setError(privateList ? workflowError(cause) : '无法更新任务插件，当前显示最近一次工作区快照。')
      } finally {
        window.clearTimeout(timeout)
        if (!signal.aborted || signal.reason === 'timeout') setBusy(false)
      }
    }
    void read()
    return () => { window.clearTimeout(timeout); controller.abort() }
  }, [api, privateList, revision])

  if (privateList && importing && drafts && !busy && !error) return (
    <WorkflowReview api={api} imported={drafts} onClose={closeImport} onImported={entry => {
      setSaved({ name: entry.name, sha256: entry.sha256 })
      setBusy(true)
      refresh(n => n + 1)
      closeImport()
    }} />
  )
  return <>
    <div className="pl-heading">
      <h2>{privateList ? '私有清单' : '已注册的任务插件'}</h2>
      <button type="button" className="pl-action pl-icon" aria-label="刷新插件目录" disabled={busy}
        onClick={() => refresh(n => n + 1)}><RefreshCw aria-hidden size={16} /></button>
    </div>
    <p>{privateList ? '仅供主人审核。已导入的工作流尚未启用，不能用于任务派发。' : '工作区已加载的任务流程。展开可查看使用场景、权限和执行器要求。'}</p>
    {busy && <p className="pl-note" role="status">正在读取目录…</p>}
    {!busy && saved && <p className="pl-note" role="status">
      {drafts?.some(row => row.name === saved.name && row.sha256 === saved.sha256)
        ? `${saved.name} 已导入 · 未启用`
        : '服务已确认保存，尚未在目录中核对。请重新读取。'}
    </p>}
    {error && <div className="pl-heading">
      <p className="pl-error" role="alert">{error}</p>
      <button type="button" className="pl-action" onClick={() => refresh(n => n + 1)}>重新读取</button>
    </div>}
    {!privateList && registeredDetail && !busy && !error && !researchShortcut(runtime) &&
      <p className="pl-note" role="status">该插件当前不可用，已返回已注册目录。</p>}
    {!privateList ? <PluginRows items={runtime}
      target={!busy && !error && researchShortcut(runtime)?.plugin === registeredDetail ? registeredDetail : undefined} /> : drafts && !busy && <PluginRows items={drafts} privateList />}
  </>
}

export default function PluginLibrary({ view, registeredDetail }: ScreenProps) {
  const [api] = useState(() => new KernelTransport())
  const [tab, setTab] = useState<Tab>('registered')
  const [importing, setImporting] = useState(false)
  const id = useId()
  const opener = useRef<HTMLButtonElement>(null)
  const buttons = useRef<HTMLDivElement>(null)
  function select(next: Tab) {
    if (tab !== next) {
      setTab(next)
      setImporting(false)
    }
  }
  function closeImport() {
    setImporting(false)
    requestAnimationFrame(() => opener.current?.focus())
  }
  return <div className="plugin-library" data-plugin-library="">
    <div className="pl-frame">
      <header className="pl-heading">
        <h1>插件</h1>
        <button ref={opener} className="pl-action pl-primary" type="button" aria-expanded={importing}
          onClick={() => { setTab('private'); setImporting(!importing) }}>
          {importing ? '查看私有清单' : <><Upload aria-hidden size={16} />导入工作流</>}
        </button>
      </header>
      <div className="pl-tabs" role="tablist" ref={buttons} aria-label="插件分类">
        {tabs.map(([key, label], index) => <button key={key} type="button" role="tab"
          id={`${id}-${key}`} aria-selected={key === tab} tabIndex={key === tab ? 0 : -1}
          aria-controls={`${id}-panel-${key}`} onClick={() => select(key)}
          onKeyDown={e => {
            let next = index
            switch (e.key) {
              case 'Home': next = 0; break
              case 'End': next = tabs.length - 1; break
              case 'ArrowLeft': next = (index + tabs.length - 1) % tabs.length; break
              case 'ArrowRight': next = (index + 1) % tabs.length; break
              default: return
            }
            e.preventDefault()
            buttons.current?.querySelectorAll('button')[next].focus()
            select(tabs[next][0])
          }}>{label}</button>)}
      </div>
      {tabs.map(([key]) => <div key={key} role="tabpanel" id={`${id}-panel-${key}`}
        aria-labelledby={`${id}-${key}`} hidden={tab !== key}>
        {tab === key && (tab === 'capabilities' ? <Capabilities /> : <Catalog
          api={api} snapshot={view.plugins} registeredDetail={registeredDetail} privateList={tab === 'private'} importing={importing} closeImport={closeImport}
        />)}
      </div>)}
    </div>
  </div>
}
