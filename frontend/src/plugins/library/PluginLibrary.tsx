import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { Blocks, Plus, RefreshCw, Search } from 'lucide-react'
import type { ScreenProps } from '../../registry/types'
import { researchShortcut } from '../../registry/contributions'
import { importedWorkflow, type ImportedWorkflow } from '../../contracts/workflow'
import type { KernelTransport } from '../../lib/transport'
import { useSharedTransport } from '../../entities/conversation/conversationTransport'
import { PageNotice, PluginPage, PluginState } from '../shared/PluginPage'
import { CapabilityUploadPublishModal, PublishExistingModal } from '../capabilities/CapabilityUploadPublishModal'
import type { PublishItem } from '../capabilities/InstalledCapabilities'
import { MarketplaceGrid } from '../capabilities/SkillMcpMarketplace'
import { errorText, useCatalog, useMarketplace } from '../capabilities/useCatalog'
import { PluginsTabPanel } from './PluginsTabPanel'
import { McpTabPanel } from './McpTabPanel'
import { SkillsTabPanel } from './SkillsTabPanel'
import { SourcesTabPanel } from './SourcesTabPanel'
import { WorkflowDetails, WorkflowReview } from './WorkflowReview'
import { workflowError } from './workflowFile'
import { CraftSkeleton } from '../../ui/CraftSkeleton'
import { pushStatusToast } from '../../ui/CraftToast'
import { useFullTurnSpin } from '../../ui/waitingMotion'
import { animatePillStretch } from '../../ui/glidingPill'
import './library.css'

const tabs = [['plugins', '插件'], ['mcp', 'MCP'], ['skills', 'Skill'], ['sources', '商城源']] as const
type Tab = typeof tabs[number][0]
const kinds = { plugins: 'plugin', mcp: 'mcp', skills: 'skill' } as const
const labels = { plugin: '插件', mcp: 'MCP', skill: 'Skill' }
const chatActions = { plugin: '安装', mcp: '配置', skill: '编写' }

async function readDrafts(api: KernelTransport, signal: AbortSignal) {
  return importedWorkflow.array().parse(await api.importedWorkflows(signal))
}

function WorkflowDrafts({ api, revision, onChanged, query }: {
  api: KernelTransport; revision: number; onChanged: () => void; query: string
}) {
  const { data: rows, pending, failure } = useCatalog(api, revision, readDrafts)
  const [reviewing, setReviewing] = useState(false)
  const [saved, setSaved] = useState<Pick<ImportedWorkflow, 'name' | 'sha256'>>()
  const opener = useRef<HTMLButtonElement>(null)
  const needle = query.trim().toLowerCase()
  const filtered = rows?.filter(row => [row.name, row.summary, row.when_to_use, row.executor]
    .some(value => value.toLowerCase().includes(needle)))

  function closeReview() {
    setReviewing(false)
    requestAnimationFrame(() => opener.current?.focus())
  }

  const importButton = <div className="mp-actions"><button ref={opener} type="button" className="p2p-btn"
    disabled={!rows || pending || !!failure} onClick={() => setReviewing(true)}>导入工作流 YAML</button></div>
  return <div className="mp-stack">
    {failure && <p className="mp-error" role="alert">{workflowError(failure.cause)} <button type="button"
      className="p2p-btn" onClick={onChanged}>重新读取</button></p>}
    {pending && !rows && <p role="status">正在读取工作流草稿…</p>}
    {reviewing && rows && !failure ? <WorkflowReview api={api} imported={rows} onClose={closeReview} onImported={entry => {
      setSaved({ name: entry.name, sha256: entry.sha256 })
      closeReview()
      onChanged()
    }} /> : <>
      {saved && !pending && !failure && <p role="status">{rows?.some(row => row.name === saved.name && row.sha256 === saved.sha256)
        ? `${saved.name} 已导入 · 未启用`
        : '服务已确认保存，尚未在草稿目录中核对。'}</p>}
      {rows && filtered?.length ? <details className="mp-disclosure-panel">
        <summary><span>已导入工作流草稿 · {filtered.length}</span></summary>
        {filtered.map(entry => <details key={entry.name} data-workflow={entry.name}>
          <summary>{entry.name} · {entry.version} <span className="mp-tag">未启用</span></summary>
          <WorkflowDetails entry={entry} />
        </details>)}
      </details> : null}
      {importButton}
    </>}
  </div>
}

export default function PluginLibrary({ view, registeredDetail, mission, transport }: ScreenProps) {
  const api = useSharedTransport(transport)
  const { snapshot, pending, failure, refresh, revision } = useMarketplace(api)
  const refreshSpin = useFullTurnSpin(pending, 640)
  const manualRefresh = useRef(false)
  const [tab, setTab] = useState<Tab>('plugins')
  const [market, setMarket] = useState(false)
  const [query, setQuery] = useState('')
  const [upload, setUpload] = useState(false)
  const [publish, setPublish] = useState<PublishItem>()
  const id = useId()
  const buttons = useRef<HTMLDivElement>(null)
  const inkMounted = useRef(false)
  const inkRef = useRef<HTMLSpanElement>(null)
  const previousInk = useRef<{ x: number; w: number } | null>(null)
  const [ink, setInk] = useState({ x: 0, w: 0, ready: false, animate: false })
  useEffect(() => {
    if (!pending && manualRefresh.current) { manualRefresh.current = false; pushStatusToast('商城目录已刷新', 'ok', 2600) }
  }, [pending])
  useLayoutEffect(() => {
    const list = buttons.current
    if (!list) return
    const measure = () => {
      const active = list.querySelector<HTMLButtonElement>('[role="tab"][aria-selected="true"]')
      if (!active || active.offsetWidth <= 0) {
        setInk(prev => prev.ready ? { x: 0, w: 0, ready: false, animate: false } : prev)
        return
      }
      const nextX = active.offsetLeft
      const nextW = active.offsetWidth
      const shouldAnimate = inkMounted.current
      const previous = previousInk.current
      if (shouldAnimate && previous && Math.abs(previous.x - nextX) > 4) {
        animatePillStretch(inkRef.current, { x: previous.x, y: 0, w: previous.w, h: 2 }, { x: nextX, y: 0, w: nextW, h: 2 }, true)
      }
      previousInk.current = { x: nextX, w: nextW }
      inkMounted.current = true
      setInk(prev => (prev.x === nextX && prev.w === nextW && prev.ready && prev.animate === shouldAnimate)
        ? prev : { x: nextX, w: nextW, ready: true, animate: shouldAnimate })
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(list)
    const active = list.querySelector<HTMLButtonElement>('[role="tab"][aria-selected="true"]')
    if (active) observer.observe(active)
    return () => observer.disconnect()
  }, [tab])
  function select(next: Tab) {
    if (tab === next) return
    setTab(next)
    setMarket(false)
    setQuery('')
  }
  const kind = tab === 'sources' ? undefined : kinds[tab]
  const label = kind ? labels[kind] : '商城源'
  const sources = snapshot?.sources.filter(src => src.can_publish) ?? []
  const onPublish = sources.length ? setPublish : undefined
  const onOpenDailyConfig = mission?.onOpenDailyConfig
  const subject = kind === 'plugin' ? label : ' ' + label
  const empty = kind && <PluginState variant="empty" compact
    title={market ? '商城中暂无可安装的' + subject : '尚未安装' + subject}
    description={market && !snapshot?.sources.length ? '订阅商城源后，这里会显示可安装的内容。' : undefined}
    action={<button type="button" className="p2p-btn p2p-btn--primary" onClick={() => setUpload(true)}>添加 / 上传{subject}</button>}
    secondaryAction={<>
      {market && <button type="button" className="p2p-btn" onClick={() => select('sources')}>订阅商城源</button>}
      {onOpenDailyConfig && <button type="button" className="p2p-btn" onClick={() =>
        onOpenDailyConfig('请帮我' + chatActions[kind] + '适合当前工作区的' + subject + '。')}>在对话中{chatActions[kind]}</button>}
    </>} />
  const props = { api, snapshot, query, revision, onChanged: refresh, onPublish, onOpenDailyConfig, empty }
  const refreshButton = <button type="button" className="mp-icon-btn" aria-label="刷新目录" title="刷新目录" disabled={pending} onClick={() => {
    manualRefresh.current = true; refreshSpin.trigger(); refresh()
  }}>
    <RefreshCw size={16} aria-hidden className={refreshSpin.spinning ? 'craft-spin-turn' : undefined} />
  </button>
  return <PluginPage className="plugin-library" frameClassName="pl-frame pl-frame--wide" data-plugin-library=""
    icon={Blocks} title="插件" description="管理任务插件、MCP 服务、Skill 和商城源。">
    <div className="pl-tabs" role="tablist" ref={buttons} aria-label="插件分类"
      data-indicator-ready={ink.ready ? 'true' : undefined}>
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
      <span
        ref={inkRef} className="pl-tabs__ink"
        aria-hidden="true"
        data-ready={ink.ready ? 'true' : undefined}
        data-animate={ink.animate ? 'true' : undefined}
        style={ink.ready ? { width: `${ink.w}px`, transform: `translate3d(${ink.x}px, 0, 0)` } : undefined}
      />
    </div>
    {tabs.map(([key]) => <div key={key} role="tabpanel" id={id + '-panel-' + key}
      aria-labelledby={id + '-' + key} hidden={tab !== key} className="pl-panel">
      {tab === key && <div className="mp-stack">
        {kind ? <div className="mp-toolbar">
          <div className="mp-seg" role="group" aria-label="安装状态">
            <button type="button" aria-pressed={!market} onClick={() => setMarket(false)}>已安装</button>
            <button type="button" aria-pressed={market} onClick={() => setMarket(true)}>商城可装</button>
          </div>
          <label className="pl-search"><Search size={16} aria-hidden />
            {kind === 'plugin' ? <input type="search" aria-label="搜索插件" placeholder="搜索"
              value={query} onChange={e => setQuery(e.target.value)} /> : <input type="search" aria-label={'搜索 ' + label}
              placeholder="搜索" value={query} onChange={e => setQuery(e.target.value)} />}
          </label>
          <button type="button" className="p2p-btn p2p-btn--primary" aria-label="添加 / 上传" title="添加 / 上传" onClick={() => setUpload(true)}>
            <Plus size={15} aria-hidden /><span>添加 / 上传</span>
          </button>
          {refreshButton}
        </div> : <div className="pl-bar"><strong>Registry v1</strong>{refreshButton}</div>}
        {failure && <PageNotice tone="danger" role="alert">{errorText(failure.cause, '无法读取商城目录，请刷新重试。')}</PageNotice>}
        {pending && !snapshot && <CraftSkeleton loading={pending} variant="cards" count={6} />}
        {tab === 'sources' ? snapshot && <SourcesTabPanel api={api} snapshot={snapshot} onChanged={refresh} />
          : market ? snapshot && <MarketplaceGrid {...props} snapshot={snapshot} kind={kind} />
          : tab === 'plugins' ? <PluginsTabPanel {...props} plugins={view.plugins} drafts={<WorkflowDrafts {...props} />}
            resolveDetail={registeredDetail ? runtime => researchShortcut(runtime)?.plugin === registeredDetail ? registeredDetail : undefined : undefined} />
          : tab === 'mcp' ? <McpTabPanel {...props} /> : <SkillsTabPanel {...props} />}
      </div>}
    </div>)}
    {upload && kind && <CapabilityUploadPublishModal kind={kind} api={api} sources={sources} onOpenDailyConfig={onOpenDailyConfig}
      onChanged={refresh} onClose={() => setUpload(false)} />}
    {publish && <PublishExistingModal item={publish} api={api} sources={sources} onChanged={refresh} onClose={() => setPublish(undefined)} />}
  </PluginPage>
}
