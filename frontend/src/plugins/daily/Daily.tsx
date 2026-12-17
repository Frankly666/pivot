import { requestUuid } from '../../lib/ids'
import { isCloud } from '../../lib/cloud'
import { tabState } from '../../lib/prefs'
import { useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { PanelLeft, SquarePen, X } from 'lucide-react'
import { KernelTransport } from '../../lib/transport'
import type { MessageDto } from '../../contracts/api'
import type { Thread } from '../../contracts/daily'
import { getAppearanceMode, resolveAppearance, subscribeAppearance } from '../../lib/appearance'
import { OrcaComposer } from '../../features/mission/OrcaComposer'
import { OrcaMessageRow } from '../../features/mission/OrcaMessageRow'
import { PromptBubble, type PromptPreview } from '../../features/mission/PromptBubble'
import { attachmentTitles } from '../../features/mission/orcaChatMessages'
import { createChatDrafts } from '../../features/mission/chatDrafts'
import './daily.css'

const api = new KernelTransport()
const drafts = createChatDrafts('pivot.daily.draft.')
const threadKey = 'pivot.daily.current'
const queues = new Map<string,Promise<unknown>>()
const retries = new Map<string,{ signature: string; id: string }>()

interface Pending {
  thread: string
  client: string
  text: string
  preview?: PromptPreview
  accepted?: boolean
}

/** Keep pending sends across thread changes. Only a matching user echo in this
 * thread can retire a preview, even when it beats the HTTP response. */
function useDailyOutbox(id: string) {
  const [pending, setPending] = useState<Pending[]>([])
  const inFlight = useRef(new Set<string>())
  const confirm = useCallback((messages: MessageDto[]) => {
    const users = new Set(messages.filter(row => row.role === 'user').map(row => row.client_message_id))
    for (const user of users) inFlight.current.delete(user)
    setPending(list => list.length ? list.filter(p => p.thread !== id || !users.has(p.client)) : list)
  }, [id])

  function send(text: string, handles: readonly string[] = [], preview?: PromptPreview) {
    const signature = JSON.stringify([text, handles])
    const retry = retries.get(id)
    const reuse = retry?.signature === signature
    const client = reuse ? retry.id : requestUuid()
    retries.delete(id)
    inFlight.current.add(client)
    setPending(list => [...list, { thread: id, client, text, preview: reuse ? { titles: preview?.titles ?? [] } : preview }])
    const request = async () => {
      try {
        await api.ask(id, { client_message_id: client, text, attachments: handles.map(handle => ({ handle })) })
        setPending(list => list.map(p => p.client === client ? { ...p, accepted: true } : p))
      } catch (error) {
        if (!inFlight.current.has(client)) return
        retries.set(id, { signature, id: client })
        setPending(list => list.filter(p => p.client !== client))
        throw error
      } finally { inFlight.current.delete(client) }
    }
    const current = (queues.get(id) ?? Promise.resolve()).then(request,request)
    queues.set(id,current)
    const clear = () => { if (queues.get(id) === current) queues.delete(id) }
    current.then(clear,clear)
    return current
  }
  return { pending: pending.filter(p => p.thread === id), send, confirm }
}

const compact = '(max-width: 767px)'
function watchWidth(notify: () => void) {
  const media = window.matchMedia(compact)
  media.addEventListener('change', notify)
  return () => media.removeEventListener('change', notify)
}

export default function Daily() {
  const mobile = useSyncExternalStore(watchWidth, () => window.matchMedia(compact).matches, () => false)
  const history = useRef<HTMLDialogElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const [drawer, setDrawer] = useState(false)
  const [id, choose] = useState(() => tabState.getItem(threadKey) || requestUuid())
  const outbox = useDailyOutbox(id)
  const [expanded,toggle] = useState(() => tabState.getItem('pivot.daily.fold') !== '1')
  const [threads,list] = useState<Thread[]>([])
  const [error,setError] = useState(false)
  const [rev,change] = useState(0)
  const reload = useCallback(() => change(v => v+1),[])

  useEffect(() => {
    if (!mobile) setDrawer(false)
  }, [mobile])
  function closeHistory() {
    history.current?.close()
    setDrawer(false)
    trigger.current?.focus({ preventScroll: true })
  }
  function selectThread(thread: string) {
    choose(thread)
    if (mobile) closeHistory()
  }
  function toggleHistory() {
    if (mobile) {
      history.current?.showModal()
      setDrawer(true)
    } else {
      tabState.setItem('pivot.daily.fold', expanded ? '1' : '0')
      toggle(!expanded)
    }
  }

  useEffect(() => {
    tabState.setItem(threadKey,id)
    const abort = new AbortController()
    void api.threads(abort.signal).then(rows => { list(rows); setError(false) })
      .catch(() => { if (!abort.signal.aborted) setError(true) })
    return () => abort.abort()
  },[id,rev])
  const title = threads.find(t => t.id===id)?.title
  const threadList = <>
    {!isCloud() && <button onClick={() => selectThread(requestUuid())}><SquarePen size={16}/>新建对话</button>}
    <h2>历史对话</h2>
    {error ? <button onClick={reload}>读取失败，重试</button> : threads.map(t =>
      <button key={t.id} title={t.title} aria-current={t.id===id ? 'page' : undefined}
        onClick={() => selectThread(t.id)}><span>{t.title}</span></button>)}
    {!error && !threads.length && <p>{isCloud() ? '暂无历史对话。' : '开始提问后，对话会保存在这里。'}</p>}
  </>
  return <div className="daily">
    {mobile ? <dialog className="daily-drawer" ref={history} aria-label="历史对话"
      onCancel={event => { event.preventDefault(); closeHistory() }}
      onClick={event => { if (event.target === event.currentTarget) closeHistory() }}>
      <aside className="daily-history">
        <button className="daily-dismiss" aria-label="关闭历史对话" onClick={closeHistory}><X size={18}/></button>
        <div>{threadList}</div>
      </aside>
    </dialog> : expanded && <aside className="daily-history">{threadList}</aside>}
    <section className="daily-main">
      <header>
        <button aria-label="切换历史对话" ref={trigger} aria-expanded={mobile ? drawer : expanded}
          aria-haspopup={mobile ? 'dialog' : undefined} onClick={toggleHistory}><PanelLeft size={17}/></button>
        <strong>{title || (isCloud() ? '历史对话' : '新对话')}</strong>
        {!isCloud() && (mobile || !expanded) && <button aria-label="新建对话" onClick={() => choose(requestUuid())}><SquarePen size={17}/></button>}
      </header>
      <Conversation key={id} id={id} reload={reload} {...outbox}/>
    </section>
  </div>
}

function Conversation({ id, reload, pending, send, confirm }: { id: string; reload: () => void } & ReturnType<typeof useDailyOutbox>) {
  const scheme = useSyncExternalStore(subscribeAppearance, () => resolveAppearance(getAppearanceMode()), () => 'light')
  const [rows,update] = useState<MessageDto[]>([])
  const [partial,delta] = useState({turn:'',text:''})
  const [offline,disconnect] = useState(false)
  const [ready,setReady] = useState(false)
  const [revision,refresh] = useState(0)
  const scroller = useRef<HTMLDivElement>(null)
  const resync = useRef<() => void>(() => {})
  const restored = useRef(false)
  const position = 'pivot.daily.scroll.' + id
  const [reading, setReading] = useState(() => !!tabState.getItem(position))
  const waiting = pending.some(p => p.accepted)
  const active = rows.find(m => m.role==='user' && ['processing','pending'].includes(m.status))
  const stream = active?.turn_id === partial.turn ? partial.text : ''
  useEffect(() => {
    let alive = true
    let sequence = 0
    const abort = new AbortController()
    const sync = async () => {
      const seq = ++sequence
      try {
        const messages = await api.conversation(id,abort.signal)
        if (!alive || seq !== sequence) return
        confirm(messages); update(messages); setReady(true); disconnect(false)
        if (messages.length) reload()
      } catch { if (alive && seq === sequence) disconnect(true) }
    }
    resync.current = sync
    void sync()
    const close = api.followDaily(id, sync, (turn,text) => delta({turn,text}), () => disconnect(true))
    return () => { alive=false; abort.abort(); close() }
  }, [id, revision, reload, confirm])
  useEffect(() => {
    if (!active && !waiting) return
    const timer = window.setInterval(() => resync.current(), 5000)
    return () => window.clearInterval(timer)
  }, [active?.turn_id, waiting])
  useLayoutEffect(() => {
    const el = scroller.current
    if (!el || !ready || (!rows.length && !pending.length)) return
    const saved = tabState.getItem(position)
    if (!saved) el.scrollTop = el.scrollHeight
    else if (!restored.current) el.scrollTop = Number(saved)
    restored.current = true
  },[position,rows,stream,ready,pending.length])
  const empty = ready && !rows.length && !pending.length
  const retry = () => refresh(n => n+1)
  return <div className="daily-chat native-chat-appearance" data-orca-chat="" data-native-chat-root="true"
    data-native-chat-scheme={scheme} data-empty={empty}>
    {offline && <div role="alert">对话连接已断开 <button onClick={retry}>重新连接</button></div>}
    {!ready && !offline && <p role="status">读取对话中…</p>}
    {empty ? <div className="daily-welcome"><h1>{isCloud() ? '暂无对话记录' : '想聊点什么？'}</h1></div> :
      <div className="daily-scroll" ref={scroller} data-reading-history={reading || undefined} onScroll={({currentTarget: el}) => {
        const away = el.scrollHeight-el.scrollTop-el.clientHeight >= 60
        setReading(away)
        if (!away) tabState.removeItem(position)
        else tabState.setItem(position,String(el.scrollTop))
      }}>
        <div className="daily-column" data-native-chat-transcript-column="">
          {rows.map(m => <article key={m.id} data-role={m.role}>
            <OrcaMessageRow message={{ id:m.id, role:m.role, text:m.text, turnId:m.turn_id,
              delivery:m.status, timestamp:Date.parse(m.created_at), tools:[], attachmentTitles:attachmentTitles(m) }}/>
            {!isCloud() && m.role === 'user' && m.status==='failed' && <button onClick={() => drafts.update(id,{text:m.text})}>重新编辑</button>}
          </article>)}
          {stream && <OrcaMessageRow message={{id:partial.turn,role:'assistant',turnId:partial.turn,
            text:stream,timestamp:0,tools:[]}}/>}
          {!stream && !offline && active?.status === 'processing' && <small role="status" className="text-muted-foreground">正在回答…</small>}
          {pending.map(p => <article key={p.client} data-role="user" data-outbox-state={p.accepted ? 'accepted' : 'sending'}>
            <PromptBubble {...p.preview} body={p.text}>
              <small role="status" className="delivery">{p.accepted ? '已接收，等待同步' : '发送中'}</small>
            </PromptBubble>
          </article>)}
        </div>
      </div>}
    <div className="daily-dock">
      {reading && !empty && <button type="button" className="min-h-11 text-sm text-muted-foreground" onClick={() => {
        tabState.removeItem(position)
        if (scroller.current) scroller.current.scrollTop = scroller.current.scrollHeight
        setReading(false)
      }}>回到最新消息</button>}
      {isCloud() ? <small>云端仅展示历史对话。提问请前往「工作」中的 Super Agent。</small> : <>
      <OrcaComposer composer={{drafts,connected:!offline && ready,transport:api,scope:id,daily:id,turnId:active?.turn_id}}
        working={!!active} onStop={async () => { if (active?.turn_id) await api.stopDaily(id,active.turn_id); resync.current() }}
        onSend={async (text,handles,preview) => {
          await send(text,handles,preview)
          resync.current()
        }}/>
      <small>仅用于问答，不会创建任务或读取工作内容</small>
      </>}
    </div>
  </div>
}
