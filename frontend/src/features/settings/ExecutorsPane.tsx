import { useAgentDetection } from './AgentDetection'
import { useEffect, useMemo, useState } from 'react'
import { RefreshCw } from 'lucide-react'
import type { ExecutorProfileDto, ExecutorProfilesDto } from '../../contracts/api'
import { activeWorkerCount } from '../../ui/ConsoleTopbar'
import { KernelTransport } from '../../lib/transport'
import type { ScreenProps } from '../../registry/types'
import { composerModelView } from '../mission/composerModels'
import { AgentRow } from './AgentRow'
import { formatExpiry } from './AgentSetup'
import { WORKER_CLASSES } from './executorCatalog'
import { SettingsCard, SettingsSection } from './settingsChrome'

export { classNames, formatExpiry } from './AgentSetup'

export type ExecutorsPaneProps = ScreenProps & {
  readonly transport?: KernelTransport
  /** In-shell CollectionPage host (AppRail stays visible; no fixed overlay / X). */
  readonly fullPage?: boolean
  /** Optional leave hook (rail navigation); on the in-shell full page it also backs the
   * breadcrumb root link, so the page has a visible way back to the board. Never an X control. */
  readonly onClose?: () => void
}

export default function ExecutorsPane({
  view: consoleView, dispatch, transport: injected, fullPage = false, onClose,
}: ExecutorsPaneProps) {
  const fallback = useMemo(() => new KernelTransport(), [])
  const transport = injected ?? fallback
  const [refresh, setRefresh] = useState(0)
  const [loading, setLoading] = useState(false)
  const [profiles, setProfiles] = useState<ExecutorProfilesDto | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [failure, setFailure] = useState('')
  const [togglingWorker, setTogglingWorker] = useState<string | null>(null)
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

  const updateProfile = (id: string, saved: ExecutorProfileDto) => {
    setProfiles((current) => current ? { ...current, profiles: { ...current.profiles, [id]: saved } } : current)
  }
  const toggleWorker = async (workerId: string, nextPaused: boolean) => {
    if (!dispatch || togglingWorker) return
    setTogglingWorker(workerId)
    try { await dispatch.toggleWorker(workerId, nextPaused) }
    finally { setTogglingWorker(null) }
  }

  const models = composerModelView(consoleView?.settings).models.map((m) => m.id)
  const classes = WORKER_CLASSES.filter(id => profiles?.known_classes.includes(id))
  const enabledCount = classes.filter((id) => profiles?.profiles[id]?.enabled).length
  const workers = consoleView?.workers ?? []
  const { picker, detect } = useAgentDetection(transport,refresh,consoleView.connected,workers)
  const now = Date.now()
  const online = activeWorkerCount(workers, now)
  const onlineByClass = (executorClass: string) =>
    workers.filter((worker) => consoleView?.connected && activeWorkerCount([worker], now) > 0 && Boolean(worker.labels[`executor:${executorClass}`])).length
  return (
    <div className="agent-settings" data-mc="worker-page">
      {fullPage && <button type="button" className="agent-header-btn" onClick={onClose}>返回工作区</button>}
      <SettingsSection
        title={
          <span className="agent-section-title">
            <span>执行器</span>
            {profiles && <span className="agent-pill">已启用 {enabledCount} / {classes.length}</span>}
          </span>
        }
        description="展开执行器可调整模型、思考强度、并发和超时，并接入本机或远程执行节点。"
        action={
          <button type="button" className="agent-header-btn" disabled={loading} onClick={() => setRefresh((n) => n + 1)}>
            <RefreshCw size={13} className={loading ? 'animate-spin' : undefined} />
            <span>{loading ? '刷新中…' : '重新检测'}</span>
          </button>
        }
      >
        {picker}
        <SettingsCard>
          {failure ? (
            <div className="agent-state" role="alert">
              <span>{failure}</span>
              <button type="button" className="agent-header-btn" onClick={() => setRefresh((n) => n + 1)}>重试</button>
            </div>
          ) : !profiles ? (
            <div className="agent-state" role="status">正在读取执行器档案…</div>
          ) : !classes.length ? (
            <div className="agent-state">当前没有可配置的执行器。</div>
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
                    open={selected === id}
                    onToggle={() => setSelected(selected === id ? null : id)}
                    onSaved={(saved) => updateProfile(id, saved)}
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
            <span>执行节点</span>
            <span className={`agent-pill${online > 0 && consoleView?.connected ? ' is-online' : ''}`}>
              {consoleView?.connected ? `${online} / ${workers.length} 在线` : '连接中断'}
            </span>
          </span>
        }
        description={
          !consoleView?.connected
            ? '重新连接后会更新节点状态。'
            : online
              ? '节点将按执行器与能力标签自动领取匹配的任务。'
              : '目前没有可用节点。展开上方执行器完成本机配置或远程接入。'
        }
      >
        <SettingsCard>
          <div className="pivot-nodes">
            {workers.length === 0 ? (
              <p className="agent-state">暂未登记任何执行节点。</p>
            ) : (
              <details open={workers.length <= 5}>
                <summary>节点详情（共 {workers.length} 台）</summary>
                <ul>
                  {workers.map((worker) => {
                    const isOnline = consoleView.connected && activeWorkerCount([worker], now) > 0
                    const status = worker.revoked ? '已撤销' : worker.paused ? '已暂停'
                      : !consoleView.connected ? '状态未知' : isOnline ? '在线' : '离线'
                    const tone = worker.revoked ? 'muted' : worker.paused ? 'warn' : isOnline ? 'online' : 'muted'
                    const osLabel = worker.labels?.os === 'linux' ? 'Linux' : worker.labels?.os === 'mac' ? 'macOS' : typeof worker.labels?.os === 'string' ? worker.labels.os : null
                    const tags = [osLabel, worker.labels?.readonly_only ? '只读' : null].filter(Boolean) as string[]
                    return (
                      <li key={worker.id}>
                        <span className="pivot-node-name" title={worker.id}>
                          <i className={`pivot-node-dot is-${tone}`} aria-hidden="true" />
                          <span>{worker.name || worker.id}</span>
                          {tags.length > 0 && <small className="pivot-node-tags">{tags.join(' · ')}</small>}
                        </span>
                        <span className="pivot-node-status">{status}</span>
                        <span className="pivot-node-meta">并发上限 {worker.capacity}</span>
                        <span className="pivot-node-meta">{worker.last_seen_at ? '上次心跳 ' + formatExpiry(worker.last_seen_at) : '暂无心跳'}</span>
                        {!worker.revoked && dispatch && (
                          <button
                            type="button"
                            className="pivot-node-action"
                            disabled={!consoleView.connected || togglingWorker === worker.id}
                            onClick={() => void toggleWorker(worker.id, !worker.paused)}
                          >
                            {worker.paused ? '恢复' : '暂停'}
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
