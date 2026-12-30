import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { PanelLeft, SlidersHorizontal, SquarePen } from 'lucide-react'
import type { ScreenProps } from '../../registry/types'
import { isRestrictedCloud } from '../../lib/cloud'
import { requestUuid } from '../../lib/ids'
import { tabState } from '../../lib/prefs'
import { useSharedTransport } from '../../entities/conversation/conversationTransport'
import { DAILY_THREAD_KEY, DAILY_MODE_KEY, useDailyThreads } from '../../entities/conversation/useDailyThreads'
import { DailyConversationView } from './DailyConversationView'
import { DailyHistorySidebar } from './DailyHistorySidebar'
import { OverlayScrollbar } from '../../ui/OverlayScrollbar'
import { PluginPage } from '../shared/PluginPage'
import { shouldAutoCollapseDailySidebar } from '../../features/shell/sidebarAutoCollapse'
import './daily.css'

const compact = '(max-width: 767px)'
function watchWidth(notify: () => void) {
  const media = window.matchMedia(compact)
  media.addEventListener('change', notify)
  return () => media.removeEventListener('change', notify)
}

export default function Daily({ dispatch, mission, view, transport: injectedTransport }: Partial<ScreenProps> = {}) {
  const transport = useSharedTransport(injectedTransport)
  const mobile = useSyncExternalStore(watchWidth, () => window.matchMedia(compact).matches, () => false)
  const historyRef = useRef<HTMLDivElement>(null)
  const history = useRef<HTMLDialogElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const [drawer, setDrawer] = useState(false)
  const [id, choose] = useState(() => tabState.getItem(DAILY_THREAD_KEY) || requestUuid())
  const [expanded, toggle] = useState(() => tabState.getItem('pivot.daily.fold') !== '1')
  const [autoFolded, setAutoFolded] = useState(false)
  const manualFoldRef = useRef(false)
  const [handledConfigRev, setHandledConfigRev] = useState(0)
  const cloud = isRestrictedCloud()
  useEffect(() => {
    const media = window.matchMedia('(max-width: 1099px)')
    const sync = () => {
      if (mobile) { setAutoFolded(false); return }
      const shouldFold = shouldAutoCollapseDailySidebar(window.innerWidth, expanded)
      if (shouldFold && !manualFoldRef.current && expanded) setAutoFolded(true)
      else if (!shouldFold && autoFolded && !manualFoldRef.current) setAutoFolded(false)
    }
    sync()
    media.addEventListener('change', sync)
    window.addEventListener('resize', sync)
    return () => { media.removeEventListener('change', sync); window.removeEventListener('resize', sync) }
  }, [autoFolded, expanded, mobile])
  const configRequest = !cloud ? mission?.dailyConfigRequest : undefined
  useEffect(() => {
    if (!configRequest || configRequest.revision === handledConfigRev) return
    setHandledConfigRev(configRequest.revision)
    tabState.setItem(DAILY_MODE_KEY + configRequest.threadId, configRequest.mode ?? 'codex')
    choose(configRequest.threadId)
  }, [configRequest, handledConfigRev])
  const closeHistory = () => {
    history.current?.close()
    setDrawer(false)
    trigger.current?.focus({ preventScroll: true })
  }
  const threads = useDailyThreads(transport, id, choose, mobile)
  const selectThread = (threadId: string) => threads.selectThread(threadId, closeHistory)
  const sidebarProps = {
    threads: threads.threads,
    activeId: id,
    threadsReady: threads.threadsReady,
    error: threads.error,
    onReload: threads.reload,
    onSelect: selectThread,
    onNew: () => selectThread(requestUuid()),
    canManage: !cloud,
    onUpdateThread: !cloud ? ((threadId: string, patch: Parameters<typeof threads.updateThreadMeta>[1]) => { void threads.updateThreadMeta(threadId, patch) }) : undefined,
    onDeleteThread: !cloud ? ((threadId: string) => { void threads.deleteThread(threadId) }) : undefined,
  }
  const cloudNotice = <>{cloud && <small>仅用于问答，不会创建任务或读取工作内容</small>}</>
  const historyOpen = expanded && !autoFolded
  return <PluginPage split className={!mobile && !historyOpen ? 'daily daily--folded' : 'daily'} aria-label="对话">
    {mobile ? <dialog className="daily-drawer" ref={history} aria-label="历史对话" onCancel={event => { event.preventDefault(); closeHistory() }} onClick={event => { if (event.target === event.currentTarget) closeHistory() }}><DailyHistorySidebar {...sidebarProps} onClose={closeHistory} /></dialog> : <div className={`daily-history-host${historyOpen ? '' : ' is-collapsed'}`} aria-hidden={!historyOpen} inert={!historyOpen || undefined}><DailyHistorySidebar {...sidebarProps} scrollRef={historyRef} /><OverlayScrollbar scrollRef={historyRef} groupSelector=".daily-history__group" /></div>}
    <section className="daily-main" aria-label="当前对话"><header>
      <button type="button" className="p2p-btn p2p-btn--ghost p2p-btn--icon daily-toggle" data-daily-sidebar-toggle aria-label="切换历史对话" ref={trigger} aria-expanded={mobile ? drawer : historyOpen} aria-haspopup={mobile ? 'dialog' : undefined} onClick={() => { if (mobile) { history.current?.showModal(); setDrawer(true) } else if (autoFolded) { manualFoldRef.current = true; setAutoFolded(false); tabState.setItem('pivot.daily.fold', '0'); toggle(true) } else { manualFoldRef.current = true; tabState.setItem('pivot.daily.fold', expanded ? '1' : '0'); toggle(!expanded) } }}><PanelLeft size={16} aria-hidden /></button>
      <strong title={threads.title || '新对话'}>{threads.title || '新对话'}</strong>
      {!cloud && mission?.onOpenDailyConfig && <><span className="daily-header__spacer" aria-hidden /><button type="button" className="p2p-btn p2p-btn--ghost daily-header__quick" onClick={() => mission.onOpenDailyConfig?.(undefined, 'codex')}><SlidersHorizontal size={14} aria-hidden />一键配置</button></>}
      {(mobile || !historyOpen) && <button type="button" className="p2p-btn p2p-btn--ghost p2p-btn--icon daily-toggle" aria-label="新建对话" onClick={() => choose(requestUuid())}><SquarePen size={16} aria-hidden /></button>}
    </header><DailyConversationView key={id} id={id} reload={threads.reload} transport={transport} dispatch={dispatch} settings={view?.settings} autoConfig={configRequest?.threadId === id ? configRequest : undefined} cloudNotice={cloudNotice} /></section>
  </PluginPage>
}
