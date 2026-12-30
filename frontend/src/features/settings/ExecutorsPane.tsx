import { isCloud, isIntranetHttp } from '../../lib/cloud'
import { CloudSetup } from './CloudSetup'
import { IntranetAgentHub } from './IntranetAgentHub'
import '../../styles/worker-multica.css'
import './phone-executors.css'
import './executors-ui.css'
import { useAgentDetection } from './AgentDetection'
import { useEffect, useRef, useState } from 'react'
import { AlertCircle, ArrowLeft, Loader2, RefreshCw } from 'lucide-react'
import type { ExecutorProfileDto, ExecutorProfilesDto } from '../../contracts/api'
import { WorkerGuide } from './WorkerGuide'
import { reportsAdapter, workerSystem } from './workerReadiness'
import type { KernelTransport } from '../../lib/transport'
import { useSharedTransport } from '../../entities/conversation/conversationTransport'
import type { ScreenProps } from '../../registry/types'
import { composerModelView } from '../mission/composerModels'
import { AgentRow } from './AgentRow'
import { formatExpiry, type SetupRoute } from './AgentSetup'
import { WORKER_CLASSES } from './executorCatalog'
import { SettingsCard, SettingsSection, SettingsStatus } from './settingsChrome'
import { pushStatusToast } from '../../ui/CraftToast'
import { useFullTurnSpin } from '../../ui/waitingMotion'

export { classNames, formatExpiry } from './AgentSetup'

export type ExecutorsPaneProps = ScreenProps & {
  readonly transport?: KernelTransport
  /** In-shell CollectionPage host (AppRail stays visible; no fixed overlay / X). */
  readonly fullPage?: boolean
  /** Optional leave hook (rail navigation); on the in-shell full page it also backs the
   * breadcrumb root link, so the page has a visible way back to the board. Never an X control. */
  readonly onClose?: () => void
}

export default function ExecutorsPane(props: ExecutorsPaneProps) {
  return isCloud()
    ? (isIntranetHttp()
      ? <IntranetAgentHub view={props.view} dispatch={props.dispatch} transport={props.transport} onOpenDailyConfig={props.mission?.onOpenDailyConfig} />
      : <CloudSetup dispatch={props.dispatch} page={props.fullPage} />)
    : <LocalExecutors {...props} />
}

type NodeTone = 'online' | 'warn' | 'muted'

function LocalExecutors({
  view: consoleView, dispatch, transport: injected, fullPage = false, onClose, mission,
}: ExecutorsPaneProps) {
  const transport = useSharedTransport(injected)
  const [refresh, setRefresh] = useState(0)
  const [loading, setLoading] = useState(false)
  const [profiles, setProfiles] = useState<ExecutorProfilesDto | null>(null)
  const [setup, setSetup] = useState<{ id: string; route: SetupRoute }>()
  const [selected, setSelected] = useState<string | null>(null)
  const [failure, setFailure] = useState('')
  const [togglingWorker, setTogglingWorker] = useState<string | null>(null)
  const [nodeError, setNodeError] = useState('')
  const refreshSpin = useFullTurnSpin(loading, 640)
  const manualRefresh = useRef(false)
  useEffect(() => {
    let active = true
    setFailure('')
    setLoading(true)
    void transport.fetchExecutorProfiles().then((data) => {
      if (!data.profiles || !Array.isArray(data.known_classes)) throw new Error('未收到执行器档案')
      if (active) setProfiles(data)
    }).catch((error) => {
      if (active) setFailure(error instanceof Error ? error.message : '档案读取失败')
    }).finally(() => {
      if (active) setLoading(false)
    })
    return () => { active = false }
  }, [transport, refresh])
  useEffect(() => {
    if (!loading && manualRefresh.current) { manualRefresh.current = false; pushStatusToast('执行器档案已刷新', 'ok', 2600) }
  }, [loading])
  const requestRefresh = () => { manualRefresh.current = true; refreshSpin.trigger(); setRefresh(n => n + 1) }

  const updateProfile = (id: string, saved: ExecutorProfileDto) => {
    setProfiles((current) => current ? { ...current, profiles: { ...current.profiles, [id]: saved } } : current)
  }
  const toggleWorker = async (workerId: string, nextPaused: boolean) => {
    if (!dispatch || togglingWorker) return
    setTogglingWorker(workerId)
    setNodeError('')
    try { await dispatch.toggleWorker(workerId, nextPaused) }
    catch (error) { setNodeError(error instanceof Error ? error.message : '操作未完成，请稍后重试。') }
    finally { setTogglingWorker(null); detection.check() }
  }

  const models = composerModelView(consoleView?.settings).models.map((m) => m.id)
  const classes = WORKER_CLASSES.filter(id => profiles?.known_classes.includes(id))
  const enabledCount = classes.filter((id) => profiles?.profiles[id]?.enabled).length
  const detection = useAgentDetection(transport, refresh, consoleView.connected, consoleView.workers ?? [], dispatch.observeWorkers)
  const { available: workers, detect, now } = detection
  const recent = workers.filter(worker => consoleView.connected && !detection.issue(worker))
  const online = recent.length
  const onlineByClass = (id: string) => recent.filter(worker => reportsAdapter(worker, id)).length
  function configure(id: string, route?: SetupRoute) {
    setSelected(id)
    setSetup(route ? { id, route } : undefined)
    if (route) return
    requestAnimationFrame(() => {
      const row = document.querySelector<HTMLElement>(`.agent-row[data-agent="${id}"]`)
      const first = row?.querySelector<HTMLAnchorElement>('.agent-guide a')
      const probe = detect(id)
      const destination = (!probe.remote && probe.installed === false ? first : row?.querySelector<HTMLButtonElement>('[aria-label^=执行模型]'))
        ?? row?.querySelector<HTMLButtonElement>('.agent-expand')
      destination?.focus({ preventScroll: true })
      destination?.scrollIntoView?.({ block: 'center' })
    })
  }
  return (
    <div className="agent-settings p2-executors" data-mc="worker-page">
      {fullPage && (
        <div className="p2-executors__topbar">
          <button type="button" className="agent-header-btn p2-executors__back" onClick={onClose}>
            <ArrowLeft size={16} aria-hidden="true" />
            返回工作区
          </button>
        </div>
      )}
      <WorkerGuide detection={detection} profiles={profiles} modelIds={models} paused={consoleView.paused}
        loading={loading || (!profiles && !failure)} failure={!consoleView.connected || Boolean(failure)} connected={consoleView.connected}
        onConfigure={configure} onOpenDailyConfig={mission?.onOpenDailyConfig} />
      <SettingsSection
        title={
          <span className="agent-section-title">
            <span>可用工具</span>
            {profiles && <span className="agent-pill">已启用 {enabledCount} / {classes.length}</span>}
          </span>
        }
        description="展开调整模型、思考强度与并发。"
        action={
          <button type="button" className="agent-header-btn p2-executors__refresh" disabled={loading} aria-busy={loading}
            onClick={requestRefresh}>
            {loading ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <RefreshCw size={16} className={refreshSpin.spinning ? 'craft-spin-turn' : undefined} aria-hidden="true" />}
            <span>{loading ? '刷新中…' : '刷新'}</span>
          </button>
        }
      >
        <SettingsCard>
          {failure ? (
            <div className="agent-state p2-executors__state" data-tone="danger" role="alert">
              <span className="p2-executors__state-text">
                <AlertCircle size={16} aria-hidden="true" />
                <span>{failure}</span>
              </span>
              <button type="button" className="agent-header-btn" onClick={requestRefresh}>
                <RefreshCw size={16} className={refreshSpin.spinning ? 'craft-spin-turn' : undefined} aria-hidden="true" />
                重试
              </button>
            </div>
          ) : !profiles ? (
            <div className="agent-state p2-executors__state" role="status" aria-busy="true">
              <span className="p2-executors__state-text">
                <Loader2 size={16} className="animate-spin" aria-hidden="true" />
                <span>正在读取工具列表…</span>
              </span>
            </div>
          ) : !classes.length ? (
            <div className="agent-state p2-executors__state">
              <span className="p2-executors__state-text">当前没有可配置的工具。</span>
            </div>
          ) : (
            <div className="agent-list">
              {classes.map((id) => {
                const profile = profiles.profiles[id]
                return profile ? (
                  <AgentRow
                    key={id}
                    id={id}
                    detection={detect(id)}
                    initial={profile}
                    models={models}
                    transport={transport}
                    connected={consoleView.connected}
                    onlineNodes={onlineByClass(id)}
                    onRecheck={detection.check}
                    setup={setup?.id === id ? setup : undefined}
                    open={selected === id}
                    onToggle={() => { setSetup(undefined); setSelected(selected === id ? null : id) }}
                    onSaved={(saved) => updateProfile(id, saved)}
                    onOpenDailyConfig={mission?.onOpenDailyConfig}
                  />
                ) : <div key={id} className="agent-state" role="alert">{id} 缺少执行器档案</div>
              })}
            </div>
          )}
        </SettingsCard>
      </SettingsSection>

      <SettingsSection
        title={
          <span className="agent-section-title">
            <span>已连接设备</span>
            <span className={`agent-pill${online > 0 && consoleView?.connected ? ' is-online' : ''}`}>
              {consoleView?.connected ? `${online} / ${workers.length} 在线` : '连接中断'}
            </span>
          </span>
        }
        description={
          !consoleView?.connected
            ? '重新连接后会更新设备状态。'
            : online
              ? '最近 90 秒内保持在线的设备。能否接单取决于工具与权限。'
              : '暂无可用设备。展开上方工具完成本机或远程接入。'
        }
      >
        <SettingsCard>
          <div className="pivot-nodes p2-executors__nodes">
            {nodeError && (
              <p className="p2-executors__node-error" role="alert">
                <AlertCircle size={16} aria-hidden="true" />
                {nodeError}
              </p>
            )}
            {workers.length === 0 ? (
              <p className="agent-state">暂未连接设备。</p>
            ) : (
              <details open={workers.length <= 5}>
                <summary>设备详情（共 {workers.length} 台）</summary>
                <ul>
                  {workers.map((worker) => {
                    const isOnline = consoleView.connected && !detection.issue(worker)
                    const status = worker.revoked ? '已撤销' : worker.paused ? '已暂停'
                      : !consoleView.connected ? '状态未知' : isOnline ? '近期上报' : '待上报'
                    const tone: NodeTone = worker.revoked ? 'muted' : worker.paused ? 'warn' : isOnline ? 'online' : 'muted'
                    const osLabel = (isOnline && workerSystem(worker, now)) || '系统未核验'
                    const tags = [osLabel, worker.labels?.readonly_only ? '只读' : null].filter(Boolean) as string[]
                    return (
                      <li key={worker.id}>
                        <span className="pivot-node-name" title={worker.id}>
                          <i className={`pivot-node-dot is-${tone}`} aria-hidden="true" />
                          <span>{worker.name || worker.id}</span>
                          {tags.length > 0 && <small className="pivot-node-tags">{tags.join(' · ')}</small>}
                        </span>
                        <span className="pivot-node-status">
                          <SettingsStatus tone={tone === 'online' ? 'ok' : tone === 'warn' ? 'wait' : 'neutral'}>{status}</SettingsStatus>
                        </span>
                        <span className="pivot-node-meta">并发上限 {worker.capacity}</span>
                        <span className="pivot-node-meta">{worker.last_seen_at ? '上次记录 ' + formatExpiry(worker.last_seen_at) : '暂无记录'}</span>
                        {!worker.revoked && dispatch && (
                          <button
                            type="button"
                            className="pivot-node-action"
                            disabled={!consoleView.connected || togglingWorker === worker.id}
                            aria-busy={togglingWorker === worker.id}
                            title={!consoleView.connected ? '连接中断时无法修改节点状态' : undefined}
                            onClick={() => void toggleWorker(worker.id, !worker.paused)}
                          >
                            {togglingWorker === worker.id ? '处理中…' : worker.paused ? '恢复' : '暂停'}
                          </button>
                        )}
                      </li>
                    )
                  })}
                </ul>
              </details>
            )}
          </div>
        </SettingsCard>
      </SettingsSection>
    </div>
  )
}
