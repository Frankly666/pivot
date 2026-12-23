import { useEffect, useId, useRef, useState } from 'react'
import { Blocks, ChevronRight, RefreshCw, Search, Upload } from 'lucide-react'
import type { ScreenProps } from '../../registry/types'
import { researchShortcut } from '../../registry/contributions'
import type { PluginCatalogDto } from '../../contracts/api'
import { importedWorkflow, registeredCatalog, type ImportedWorkflow } from '../../contracts/workflow'
import { KernelTransport } from '../../lib/transport'
import { PageNotice, PluginPage, PluginState, StatusDot } from '../shared/PluginPage'
import Capabilities from '../capabilities/Capabilities'
import { WorkflowDetails, WorkflowReview } from './WorkflowReview'
import { workflowError } from './workflowFile'
import './library.css'

const tabs = [
  ['registered', '任务插件'],
  ['private', '已导入'],
  ['capabilities', '技能与工具'],
  ['host', '微内核扩展'],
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
  if (!items.length) {
    return <PluginState
      variant="empty"
      compact
      title={privateList ? '还没有导入工作流' : '当前没有已注册的任务插件'}
      description={privateList ? '可从上方选择 plugin.yaml。' : '工作区加载任务流程后，会显示在这里。'}
    />
  }
  return <>
    <label className="pl-search">
      <Search aria-hidden size={16} />
      <input type="search" aria-label="搜索插件" placeholder="搜索名称、用途或执行器" value={query}
        onChange={e => setQuery(e.target.value)} />
      <span role="status" aria-live="polite">{filtered.length} 项</span>
    </label>
    <div className="pl-list" aria-busy={false}>
      {!filtered.length && <PluginState variant="empty" compact title="未找到匹配的插件"
        description="换个关键词，或清空搜索查看全部。" />}
      {filtered.map(item => <details ref={target === item.name ? requested : undefined} key={item.name}
        data-workflow={item.name}>
        <summary>
          <span className="pl-info">
            <span className="pl-info__head"><strong>{item.name}</strong><code>{item.version}</code></span>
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

function Catalog({ api, privateList, importing, closeImport, snapshot, registeredDetail, offline }: {
  registeredDetail?: string
  api: KernelTransport
  privateList: boolean
  importing: boolean
  closeImport: () => void
  snapshot: readonly PluginCatalogDto[]
  offline?: boolean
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

  const savedVerified = !!saved && !!drafts?.some(row => row.name === saved.name && row.sha256 === saved.sha256)
  const hasData = privateList ? drafts !== undefined : runtime.length > 0
  const initialLoading = busy && !hasData
  const errorOnly = !!error && !hasData
  const staleRows = !privateList && runtime.length > 0

  return <>
    <div className="pl-heading">
      <div className="pl-heading__text">
        <h2>{privateList ? '私有清单' : '已注册的任务插件'}</h2>
        <p>{privateList
          ? '仅供主人审核。已导入的工作流尚未启用，不能用于任务派发。'
          : '工作区已加载的任务流程。展开可查看使用场景、权限和执行器要求。'}</p>
      </div>
      <button type="button" className="p2p-btn p2p-btn--ghost p2p-btn--icon pl-action pl-icon"
        aria-label="刷新插件目录" disabled={busy} onClick={() => refresh(n => n + 1)}>
        <RefreshCw aria-hidden size={16} className={busy ? 'p2p-spin' : undefined} />
      </button>
    </div>
    {initialLoading && <PluginState variant="loading" compact
      title={privateList ? '正在读取私有清单…' : '正在读取插件目录…'} />}
    {!busy && hasData && <span className="p2p-sr-only" role="status">插件目录已更新</span>}
    {busy && hasData && <p className="pl-refreshing" role="status">正在刷新目录…</p>}
    {!busy && saved && <PageNotice tone={savedVerified ? 'ok' : 'wait'} role="status">
      <StatusDot tone={savedVerified ? 'ok' : 'wait'}>{savedVerified
        ? `${saved.name} 已导入 · 未启用`
        : '服务已确认保存，尚未在目录中核对。请重新读取。'}</StatusDot>
    </PageNotice>}
    {errorOnly && <PluginState variant={offline ? 'offline' : 'error'}
      title={offline ? '控制面连接已断开' : '读取插件目录失败'}
      description={error}
      onRetry={() => refresh(n => n + 1)} retryLabel="重新读取" />}
    {!!error && hasData && <PageNotice tone="danger" role="alert"
      action={<button type="button" className="p2p-btn" disabled={busy} onClick={() => refresh(n => n + 1)}>重新读取</button>}>
      {error}
    </PageNotice>}
    {!privateList && registeredDetail && !busy && !error && !researchShortcut(runtime) &&
      <PageNotice tone="wait" role="status">该插件当前不可用，已返回已注册目录。</PageNotice>}
    {!errorOnly && !initialLoading && (!privateList ? (staleRows || !error) && <PluginRows items={runtime}
      target={!busy && !error && researchShortcut(runtime)?.plugin === registeredDetail ? registeredDetail : undefined} />
      : drafts && <PluginRows items={drafts} privateList />)}
  </>
}

function HostExtensionsPanel({ api }: { readonly api: KernelTransport }) {
  const [data, setData] = useState<Awaited<ReturnType<KernelTransport['fetchHostPlugins']>> | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(true)
  const [rev, refresh] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setBusy(true)
    setError('')
    api.fetchHostPlugins(controller.signal)
      .then(res => { if (!controller.signal.aborted) setData(res) })
      .catch(err => { if (!controller.signal.aborted) setError(err instanceof Error ? err.message : '读取微内核扩展失败') })
      .finally(() => { if (!controller.signal.aborted) setBusy(false) })
    return () => controller.abort()
  }, [api, rev])

  return (
    <div data-host-extensions="">
      <div className="pl-bar">
        <span className="pl-count">
          {data ? `已挂载 ${data.plugins.length} 个插件 · ${data.services.length} 项服务 · ${data.waterfalls.length} 条拦截链` : '微内核宿主状态'}
        </span>
        <button type="button" className="p2p-btn p2p-btn--ghost p2p-btn--icon pl-action pl-icon"
          aria-label="刷新微内核扩展" disabled={busy} onClick={() => refresh(n => n + 1)}>
          <RefreshCw aria-hidden size={16} className={busy ? 'p2p-spin' : undefined} />
        </button>
      </div>
      {error && <PageNotice tone="danger" role="alert">{error}</PageNotice>}
      {busy && !data && <PluginState variant="loading" compact title="正在读取微内核扩展…" />}
      {data && (
        <div className="pl-list">
          {(data.diagnostics ?? []).map((diag, idx) => (
            <PageNotice key={`${diag.name}-${idx}`} tone="danger" role="alert">
              扩展 {diag.name} 加载失败（已隔离）：{diag.error}
            </PageNotice>
          ))}
          {data.plugins.map(plugin => (
            <details key={plugin.name} data-host-plugin={plugin.name}>
              <summary>
                <span className="pl-info">
                  <span className="pl-info__head"><strong>{plugin.name}</strong><code>FeaturePlugin</code></span>
                  <span>依赖：{plugin.requires.join('、') || '无'}</span>
                </span>
                <span className="pl-access">已挂载</span>
                <ChevronRight aria-hidden size={16} />
              </summary>
              <div className="pl-details">
                <dl>
                  <dt>提供服务</dt><dd>{plugin.provides.join('、') || '无'}</dd>
                  <dt>依赖项</dt><dd>{plugin.requires.join('、') || '无'}</dd>
                </dl>
              </div>
            </details>
          ))}
          <PageNotice tone="ok" role="status">
            新建零改内核扩展：在工作区运行 <code>./pivot plugin new my-extension</code>，前后端将在下次启动自动发现挂载。
          </PageNotice>
        </div>
      )}
    </div>
  )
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
  return <PluginPage className="plugin-library" frameClassName="pl-frame" data-plugin-library=""
    icon={Blocks} title="插件" description="管理任务插件、已导入工作流、技能与工具。"
    actions={<button ref={opener} className="p2p-btn p2p-btn--primary pl-primary" type="button"
      aria-expanded={importing} disabled={tab === 'capabilities'}
      onClick={() => { setTab('private'); setImporting(!importing) }}>
      {importing ? '查看私有清单' : <><Upload aria-hidden size={16} />导入工作流</>}
    </button>}>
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
          buttons.current?.querySelectorAll('button')[next]?.focus()
          select(tabs[next][0])
        }}>{label}</button>)}
    </div>
    {tabs.map(([key]) => <div key={key} role="tabpanel" id={`${id}-panel-${key}`}
      aria-labelledby={`${id}-${key}`} hidden={tab !== key} className="pl-panel">
      {tab === key && (tab === 'capabilities' ? <Capabilities /> : tab === 'host' ? <HostExtensionsPanel api={api} /> : <Catalog
        api={api} snapshot={view.plugins} registeredDetail={registeredDetail}
        privateList={tab === 'private'} importing={importing} closeImport={closeImport}
        offline={view.connected === false} />)}
    </div>)}
  </PluginPage>
}
