import { tabState } from '../../lib/prefs'
import { useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { PanelLeft, SquarePen } from 'lucide-react'
import { KernelTransport } from '../../lib/transport'
import type { MessageDto } from '../../contracts/api'
import type { Thread } from '../../contracts/daily'
import { getAppearanceMode, resolveAppearance, subscribeAppearance } from '../../lib/appearance'
import { OrcaComposer } from '../../features/mission/OrcaComposer'
import { OrcaMessageRow } from '../../features/mission/OrcaMessageRow'
import { attachmentTitles } from '../../features/mission/orcaChatMessages'
import { createChatDrafts } from '../../features/mission/chatDrafts'
import './daily.css'

const api = new KernelTransport()
const drafts = createChatDrafts('pivot.daily.draft.')
const threadKey = 'pivot.daily.current'
const queues = new Map<string,Promise<unknown>>()
const retries = new Map<string,{ signature: string; id: string }>()

function send(id: string, text: string, handles: readonly string[] = []) {
  const signature = JSON.stringify([text, handles])
  const request = async () => {
    const retry = retries.get(id)
    const client = retry?.signature === signature ? retry.id : crypto.randomUUID()
    retries.set(id, { signature, id: client })
    await api.ask(id, { client_message_id: client, text, attachments: handles.map(handle => ({ handle })) })
    retries.delete(id)
  }
  const current = (queues.get(id) ?? Promise.resolve()).then(request,request)
  queues.set(id,current)
  const clear = () => { if (queues.get(id) === current) queues.delete(id) }
  current.then(clear,clear)
  return current
}

export default function Daily() {
  const [id, choose] = useState(() => tabState.getItem(threadKey) || crypto.randomUUID())
  const [expanded,toggle] = useState(() => tabState.getItem('pivot.daily.fold') !== '1')
  const [threads,list] = useState<Thread[]>([])
  const [error,setError] = useState(false)
  const [rev,change] = useState(0)
  const reload = useCallback(() => change(v => v+1),[])
  useEffect(() => {
    tabState.setItem(threadKey,id)
    const abort = new AbortController()
    void api.threads(abort.signal).then(rows => { list(rows); setError(false) })
      .catch(() => { if (!abort.signal.aborted) setError(true) })
    return () => abort.abort()
  },[id,rev])
  const title = threads.find(t => t.id===id)?.title
  return <div className="daily">
    {expanded && <aside className="daily-history">
      <button onClick={() => choose(crypto.randomUUID())}><SquarePen size={16}/>新建对话</button>
      <h2>历史对话</h2>
      {error ? <button onClick={reload}>读取失败，重试</button> : threads.map(t =>
        <button key={t.id} title={t.title} aria-current={t.id===id ? 'page' : undefined}
          onClick={() => choose(t.id)}><span>{t.title}</span></button>)}
      {!error && !threads.length && <p>开始提问后，对话会保存在这里。</p>}
    </aside>}
    <section className="daily-main">
      <header>
        <button aria-label="切换历史对话" aria-expanded={expanded} onClick={() => {
          tabState.setItem('pivot.daily.fold',expanded ? '1' : '0'); toggle(!expanded)
        }}><PanelLeft size={17}/></button>
        <strong>{title || '新对话'}</strong>
        {!expanded && <button aria-label="新建对话" onClick={() => choose(crypto.randomUUID())}><SquarePen size={17}/></button>}
      </header>
      <Conversation key={id} id={id} reload={reload}/>
    </section>
  </div>
}

function Conversation({ id, reload }: { id: string; reload: () => void }) {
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
        update(messages); setReady(true); disconnect(false)
        if (messages.length) reload()
      } catch { if (alive) disconnect(true) }
    }
    resync.current = sync
    void sync()
    const close = api.followDaily(id, sync, (turn,text) => delta({turn,text}), () => disconnect(true))
    return () => { alive=false; abort.abort(); close() }
  }, [id, revision, reload])
  useEffect(() => {
    if (!active) return
    const timer = window.setInterval(() => resync.current(), 5000)
    return () => window.clearInterval(timer)
  }, [active?.turn_id])
  useLayoutEffect(() => {
    const el = scroller.current
    if (!el || !ready || !rows.length) return
    const saved = tabState.getItem(position)
    if (!saved) el.scrollTop = el.scrollHeight
    else if (!restored.current) el.scrollTop = Number(saved)
    restored.current = true
  },[position,rows,stream,ready])
  const empty = ready && !rows.length
  const retry = () => refresh(n => n+1)
  return <div className="daily-chat native-chat-appearance" data-orca-chat="" data-native-chat-root="true"
    data-native-chat-scheme={scheme} data-empty={empty}>
    {offline && <div role="alert">对话连接已断开 <button onClick={retry}>重新连接</button></div>}
    {!ready && !offline && <p role="status">读取对话中…</p>}
    {empty ? <div className="daily-welcome"><h1>想聊点什么？</h1></div> :
      <div className="daily-scroll" ref={scroller} onScroll={({currentTarget: el}) => {
        if (el.scrollHeight-el.scrollTop-el.clientHeight < 60) tabState.removeItem(position)
        else tabState.setItem(position,String(el.scrollTop))
      }}>
        <div className="daily-column" data-native-chat-transcript-column="">
          {rows.map(m => <article key={m.id} data-role={m.role}>
            <OrcaMessageRow message={{ id:m.id, role:m.role, text:m.text, turnId:m.turn_id,
              delivery:m.status, timestamp:Date.parse(m.created_at), tools:[], attachmentTitles:attachmentTitles(m) }}/>
            {m.status==='failed' && <button onClick={() => drafts.update(id,{text:m.text})}>重新编辑</button>}
          </article>)}
          {stream && <OrcaMessageRow message={{id:partial.turn,role:'assistant',turnId:partial.turn,
            text:stream,timestamp:0,tools:[]}}/>}
        </div>
      </div>}
    <div className="daily-dock">
      <OrcaComposer composer={{drafts,connected:!offline && ready,transport:api,scope:id,daily:id}}
        working={!!active} onStop={async () => { if (active?.turn_id) await api.stopDaily(id,active.turn_id); resync.current() }}
        onSend={async (text,handles) => {
          tabState.removeItem(position)
          await send(id,text,handles)
          resync.current()
        }}/>
      <small>仅用于问答，不会创建任务或读取工作内容</small>
    </div>
  </div>
}
