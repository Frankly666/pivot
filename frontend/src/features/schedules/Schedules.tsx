import { Fragment, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Bell, ChevronRight, Clock3, History, Loader2, Plus, RefreshCw, ScanEye, Search } from 'lucide-react'
import type { ScheduleAction, SchedulePlan, ScheduleRun } from '../../contracts/schedules'
import { TransportError } from '../../lib/transport'
import type { KernelTransport } from '../../lib/transport'
import { useSharedTransport } from '../../entities/conversation/conversationTransport'
import type { ScreenProps } from '../../registry/types'
import { PageNotice, PluginPage, PluginState, StatusDot, type StatusTone } from '../../plugins/shared/PluginPage'
import { actions, controls, requestId, ruleLabel, scheduleError, states, watches, when } from './schedule'
import { refreshScheduleUnread } from './useSchedulesUnread'
import { pushStatusToast } from '../../ui/CraftToast'
import { useFullTurnSpin } from '../../ui/waitingMotion'
import { CraftSkeleton } from '../../ui/CraftSkeleton'
import { animatePillStretch } from '../../ui/glidingPill'
import ScheduleDialog from './ScheduleDialog'
import './schedules.css'

const result = { reminded: '已提醒', changed: '有变化', unchanged: '已巡检', failed: '运行失败', skipped: '已跳过' }
const sections = ['需要留意', '接下来的计划', '已暂停', '已结束']
const feedback = { pause: '已暂停', resume: '已恢复', skip: '已跳过', archive: '已归档', read: '已读' }
const filters = { current: '全部计划', unread: '未读', paused: '暂停中', archived: '归档' }
const filterIds = Object.keys(filters) as Filter[]
type Filter = keyof typeof filters
type Pending = { plan: SchedulePlan; action: ScheduleAction; token: string }

const runTone = (status: ScheduleRun['status']): StatusTone =>
  status === 'failed' ? 'danger' : status === 'changed' ? 'wait' : status === 'skipped' ? 'neutral' : 'ok'

function impact({ plan, action }: Pending) {
  if (action === 'archive') return '归档后停止运行，仅保留历史，不能恢复。'
  if (action === 'skip') return plan.draft.schedule.type === 'once' ? '跳过这次后，计划将结束。' : '只跳过下一次，之后按原计划运行。'
  if (action === 'run') return '现在运行一次，不改变原排期。'
  return controls[action] + '此计划？'
}

function RunHistory({ api, plan }: { api: KernelTransport; plan: SchedulePlan }) {
  const [runs, setRuns] = useState<ScheduleRun[]>([])
  const [more, setMore] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const active = useRef<AbortController | null>(null)
  const load = useCallback(async (before?: string) => {
    if (active.current) return
    const req = new AbortController(); active.current = req; setBusy(true); setError('')
    const timer = window.setTimeout(() => req.abort(), 15000)
    try {
      const data = await api.scheduleRuns(plan.id, req.signal, before)
      if (active.current !== req) return
      setRuns(old => before ? old.concat(data.items) : data.items); setMore(data.has_more)
    } catch (cause) { if (active.current === req) setError(scheduleError(cause)) }
    finally { clearTimeout(timer); if (active.current === req) { active.current = null; setBusy(false) } }
  }, [api, plan.id])
  useEffect(() => { void load(); return () => { active.current?.abort(); active.current = null } }, [load])
  const zone = plan.draft.timezone; return <section className="sc-runs" data-schedule-runs="" aria-label="运行历史" aria-busy={busy}>
    <h3><History size={16} aria-hidden />运行历史</h3>{runs.map(r => <div className="sc-run" key={r.id} data-run={r.status}>
      <div className="sc-run__head">{r.status !== 'reminded' && <><StatusDot tone={runTone(r.status)}><strong>{result[r.status]}</strong></StatusDot> · </>}{r.trigger === 'manual' ? '手动' : '定时'} · {r.notified ? '已发站内提醒' : '未发送提醒'}</div>
      <div className="sc-run__times"><time dateTime={r.ran_at}>记录于 {when(r.ran_at, zone)}</time>{(r.trigger === 'scheduled' || r.status === 'skipped') && when(r.scheduled_at, zone) !== when(r.ran_at, zone) && <time dateTime={r.scheduled_at}>原定 {when(r.scheduled_at, zone)}</time>}</div>
      <p>{r.summary}</p>
      {r.task_ids.length > 0 && <small>关联任务：{r.task_ids.join('、')}</small>}
    </div>)}
    {error && !runs.length && <PluginState compact variant="error" title="运行历史读取失败" description={error} onRetry={() => void load()} retryLabel="重试" />}
    {error && runs.length > 0 && <PageNotice tone="danger" role="alert" action={<button type="button" className="p2p-btn" disabled={busy} onClick={() => void load(runs.at(-1)?.id)}>重试</button>}>
      {error}
    </PageNotice>}
    {!busy && !error && !runs.length && <PluginState compact variant="empty" title="还没有运行记录" description="计划运行后会在这里显示结果。" />}
    {busy && <p role="status" className="sc-runs__loading"><Loader2 className="p2p-spin" size={16} aria-hidden />正在读取…</p>}
    {!busy && !error && more && runs.length > 0 && <button type="button" className="p2p-btn sc-runs__more" onClick={() => void load(runs.at(-1)?.id)}>更早记录</button>}
  </section>
}

function rank(p: SchedulePlan) {
  if (p.unread_count || p.last_run?.status === 'failed') return 0
  return p.state === 'active' ? 1 : p.state === 'paused' ? 2 : 3
}

export default function Schedules({ view, transport: injectedTransport }: ScreenProps) {
  const api = useSharedTransport(injectedTransport)
  const [plans, setPlans] = useState<SchedulePlan[]>()
  const [loading, setLoading] = useState(false)
  const refreshSpin = useFullTurnSpin(loading, 640)
  const manualRefreshRef = useRef(false)
  const [write, setWrite] = useState(false)
  const [editing, setEditing] = useState<SchedulePlan | 'new'>()
  const [pending, setPending] = useState<Pending>()
  const [filter, setFilter] = useState<Filter>('current')
  const [query, setQuery] = useState('')
  const [open, expand] = useState('')
  const [error, setError] = useState('')
  const [stale, setStale] = useState(false)
  const [note, setNote] = useState('')
  const filtersRef = useRef<HTMLDivElement>(null), thumbRef = useRef<HTMLSpanElement>(null)
  const thumbMounted = useRef(false)
  const [thumb, setThumb] = useState({ x: 0, y: 0, w: 0, h: 0, ready: false, animate: false })
  const prevThumb = useRef<{ x: number; y: number; w: number; h: number } | null>(null)
  const list = useRef<HTMLElement>(null), disclosure = useRef<HTMLButtonElement>(null), anchor = useRef<number | null>(null)
  useLayoutEffect(() => {
    const group = filtersRef.current; if (!group) return
    const measure = () => {
      const btn = group.querySelector<HTMLButtonElement>('.sc-filter[aria-pressed="true"]')
      if (!btn || btn.offsetWidth <= 0) { setThumb(p => p.ready ? { x: 0, y: 0, w: 0, h: 0, ready: false, animate: false } : p); return }
      const next = { x: btn.offsetLeft, y: btn.offsetTop, w: btn.offsetWidth, h: btn.offsetHeight, ready: true, animate: thumbMounted.current }
      const prev = prevThumb.current
      prevThumb.current = { x: next.x, y: next.y, w: next.w, h: next.h }
      if (thumbMounted.current && prev && Math.abs(prev.x - next.x) > 4) animatePillStretch(thumbRef.current, prev, next, true)
      thumbMounted.current = true
      setThumb(p => (p.x === next.x && p.y === next.y && p.w === next.w && p.h === next.h && p.ready && p.animate === next.animate) ? p : next)
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(measure); ro.observe(group)
    const btn = group.querySelector<HTMLButtonElement>('.sc-filter[aria-pressed="true"]'); if (btn) ro.observe(btn)
    return () => { ro.disconnect() }
  }, [filter, plans])
  useLayoutEffect(() => {
    if (write || anchor.current === null) return
    const row = disclosure.current
    if (row && list.current) { list.current.scrollTop += row.getBoundingClientRect().top - anchor.current; row.focus({ preventScroll: true }) }
    else list.current?.querySelector<HTMLButtonElement>('[aria-pressed=true]')?.focus()
    anchor.current = null
  }, [plans, write])
  const reading = useRef<AbortController | null>(null)
  const writing = useRef<AbortController | null>(null)
  const refresh = useCallback(async () => {
    if (writing.current) return
    reading.current?.abort()
    const req = new AbortController(); reading.current = req; setLoading(true)
    const timer = window.setTimeout(() => req.abort(), 15000)
    try {
      const data = await api.schedules(req.signal)
      if (reading.current !== req) return
      setPlans(data.items); setStale(false); setError('')
      if (manualRefreshRef.current) {
        manualRefreshRef.current = false
        pushStatusToast('定时计划已刷新', 'ok', 2600)
      }
    } catch (cause) {
      if (reading.current !== req) return
      if (cause instanceof TransportError && cause.status === 403) setPlans(undefined)
      setError(scheduleError(cause))
    } finally { clearTimeout(timer); if (reading.current === req) { reading.current = null; setLoading(false) } }
  }, [api])
  useEffect(() => { void refresh(); return () => { reading.current?.abort(); reading.current = null; writing.current?.abort() } }, [refresh])
  useEffect(() => {
    if (editing || pending || write) return
    const tick = () => { if (!document.hidden && !reading.current) void refresh() }
    const timer = window.setInterval(tick, 60000)
    document.addEventListener('visibilitychange', tick)
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', tick) }
  }, [editing, pending, write, refresh])

  const apply = async (p: Pending) => {
    if (writing.current) return
    reading.current?.abort(); reading.current = null; setLoading(false)
    const req = new AbortController(); writing.current = req
    setWrite(true); setError(''); setNote('')
    const timer = window.setTimeout(() => req.abort(), 15000)
    try {
      const fresh = await api.scheduleAction(p.plan, p.action, p.token, req.signal)
      anchor.current = disclosure.current?.getBoundingClientRect().top ?? null
      refreshScheduleUnread()
      setPlans(prev => prev?.map(item => item.id === fresh.id ? fresh : item))
      setNote(fresh.draft.title + ' · ' + (p.action === 'run' ? fresh.last_run ? result[fresh.last_run.status] : '已运行' : feedback[p.action]))
      setPending(undefined)
    } catch (cause) {
      const status = cause instanceof TransportError ? cause.status : 0
      if (status === 403) setPlans(undefined)
      setStale(status === 409); setPending(!status || status >= 500 ? p : undefined); setError(scheduleError(cause, true))
    } finally { clearTimeout(timer); writing.current = null; setWrite(false) }
  }
  const ask = (plan: SchedulePlan, action: ScheduleAction) => {
    const p = { plan, action, token: requestId() }; setNote(''); setError('')
    if (action === 'read' || action === 'pause' || action === 'resume') void apply(p)
    else { reading.current?.abort(); reading.current = null; setLoading(false); setPending(p) }
  }
  const matching = (plans ?? []).filter(p => {
    if (filter === 'unread' ? !p.unread_count : filter === 'current' ? p.state === 'archived' : p.state !== filter) return false
    return [p.draft.title, p.draft.body, p.draft.repo, p.draft.task_id].join(' ').toLowerCase().includes(query.trim().toLowerCase())
  }).sort((a, b) => rank(a) - rank(b) || (a.next_run_at || '~').localeCompare(b.next_run_at || '~'))
  const unread = plans?.reduce((n, p) => n + p.unread_count, 0); const locked = write || !!pending
  const offline = view.connected === false; const emptyTitle = query ? '没有匹配的计划' : filter === 'unread' ? '没有未读通知' : filter === 'archived' ? '没有已归档的计划' : filter === 'paused' ? '没有暂停中的计划' : '还没有定时计划'
  return <PluginPage className="sc-ui sc-page" data-schedules="" icon={Clock3} title="定时任务"
    description="到点提醒你，或留意任务变化。只发站内通知，不派发任务。"
    actions={<>
      <button type="button" className="p2p-btn p2p-btn--ghost p2p-btn--icon sc-icon" aria-label="刷新计划"
        disabled={loading || locked} onClick={() => { setNote(''); manualRefreshRef.current = true; refreshSpin.trigger(); void refresh() }}>
        <RefreshCw size={16} className={refreshSpin.spinning ? 'craft-spin-turn' : undefined} aria-hidden />
      </button>
      <button type="button" className="p2p-btn p2p-btn--primary sc-primary" disabled={locked}
        onClick={() => setEditing('new')}><Plus size={16} aria-hidden />新建计划</button>
    </>}
    toolbar={<div className="sc-tools">
      <div className="sc-filters" role="group" ref={filtersRef} aria-label="计划筛选"
        data-thumb-ready={thumb.ready ? 'true' : undefined}>
        <span ref={thumbRef} className="sc-filters__thumb" aria-hidden="true" data-ready={thumb.ready ? 'true' : undefined}
          data-animate={thumb.animate ? 'true' : undefined}
          style={thumb.ready ? { width: `${thumb.w}px`, height: `${thumb.h}px`, transform: `translate3d(${thumb.x}px, ${thumb.y}px, 0)` } : undefined} />
        {filterIds.map((id, idx) => <button key={id} type="button" className="p2p-btn sc-filter"
          disabled={locked} aria-pressed={filter === id}
          onClick={() => { setFilter(id); setNote(''); expand('') }}
          onKeyDown={e => {
            let next = idx
            if (e.key === 'ArrowLeft') next = (idx + filterIds.length - 1) % filterIds.length
            else if (e.key === 'ArrowRight') next = (idx + 1) % filterIds.length
            else if (e.key === 'Home') next = 0
            else if (e.key === 'End') next = filterIds.length - 1
            else return
            e.preventDefault()
            filtersRef.current?.querySelectorAll<HTMLButtonElement>('.sc-filter')[next]?.focus()
            setFilter(filterIds[next]); setNote(''); expand('')
          }}>{filters[id]}{id === 'unread' && unread ? ' ' + unread : ''}</button>)}
      </div>
      <label className="sc-search"><Search size={16} aria-hidden />
        <input type="search" placeholder="搜索计划或项目" aria-label="搜索计划" value={query}
          disabled={locked} onChange={e => setQuery(e.target.value)} />
      </label>
    </div>}>
    <section className="sc-list" ref={list} aria-label="定时计划" aria-busy={loading}>
      {view.paused && <PageNotice tone="wait">工作台已暂停，计划暂不执行。</PageNotice>}
      {error && plans && <PageNotice tone="danger" role="alert"
        action={<button type="button" className="p2p-btn" disabled={loading || locked}
          onClick={() => { setNote(''); void refresh() }}>重新读取</button>}>
        {error}
      </PageNotice>}
      {note && <PageNotice tone="ok" role="status"><StatusDot tone="ok">{note}</StatusDot></PageNotice>}
      {!plans && error && <PluginState variant={offline ? 'offline' : 'error'}
        title={offline ? '控制面连接已断开' : '定时计划读取失败'} description={error}
        onRetry={() => { setNote(''); void refresh() }} retryLabel="重试" />}
      {!plans && !error && <CraftSkeleton loading={loading} variant="rows" count={5} />}
      {plans && !error && !matching.length && <PluginState variant="empty" icon={Clock3} title={emptyTitle}
        description={query ? '换个关键词，或清空搜索查看全部计划。' : filter === 'unread' ? '有新通知时会显示在这里。'
          : filter === 'archived' ? '归档后的计划会保留在这里。' : filter === 'paused' ? '暂停中的计划会显示在这里。'
          : '到点提醒你，或留意工作区里的任务变化。只发站内通知，不派发任务。也可以在工作区输入「明天 9 点提醒我复核发布清单」，核对后再创建。'} />}
      <div className="sc-list__group" key={filter}>{matching.map((plan, index) => {
        const section = filter === 'current' ? rank(plan) : -1
        const first = !index || (section >= 0 && rank(matching[index - 1]) !== section)
        const end = index === matching.length - 1 || (section >= 0 && rank(matching[index + 1]) !== section)
        const { draft: d, last_run: last } = plan
        const isOpen = open === plan.id
        const target = d.task_id ? [view.items.find(i => i.id === d.task_id)?.goal, d.task_id].filter(Boolean).join(' · ') : d.repo ?? '整个工作区'
        const Icon = d.kind === 'reminder' ? Bell : ScanEye
        const type = d.kind === 'inspect' ? '状态巡检' : '站内提醒'
        const canEdit = plan.state === 'active' || plan.state === 'paused'
        const stateTone: StatusTone = plan.state === 'active' ? 'ok' : plan.state === 'paused' ? 'wait' : 'neutral'
        return <Fragment key={plan.id}>
          {first && section >= 0 && <h2 className="sc-section">{sections[section]}</h2>}
          <article className="sc-card craft-stagger-item" style={{ '--sk-index': index } as React.CSSProperties} data-schedule-id={plan.id} data-state={plan.state}
            data-first={first || undefined} data-last={end || undefined}>
          <button type="button" className="sc-row" ref={isOpen ? disclosure : undefined} aria-expanded={isOpen}
            disabled={locked} onClick={() => { expand(isOpen ? '' : plan.id); setNote('') }}>
            <span className="sc-name"><Icon size={16} aria-hidden /><strong title={d.title}>{d.title}</strong></span>
            <span className="sc-rule">{type} · {d.schedule.type === 'once' ? '仅一次' : ruleLabel(d.schedule)} · {d.timezone}</span>
            <span className="sc-state"><StatusDot tone={stateTone}>{states[plan.state]}</StatusDot></span>
            {plan.state === 'active' && <span className="sc-date">下次 {when(plan.next_run_at, d.timezone)}</span>}
            <span className="sc-last" data-run={last?.status}>
              {plan.unread_count > 0 && <b>{plan.unread_count} 未读</b>}
              {last ? <>上次：{last.status === 'failed' && '运行失败 · '}{last.summary}</> : '尚无运行记录'}
            </span>
            {last && <time className="sc-previous" dateTime={last.ran_at}>{when(last.ran_at, d.timezone)}</time>}
            <ChevronRight size={16} aria-hidden className="sc-row__chevron" />
          </button>
          {isOpen && <div className="sc-detail">
            <strong>由 Pivot {d.kind === 'inspect' ? '只读巡检' : '发送站内提醒'}</strong>
            <p>{d.kind === 'inspect' ? target + ' · ' + watches[d.watch!] : d.body}</p>
            {d.schedule.type === 'once' && plan.state !== 'active' && <p>原定 {ruleLabel(d.schedule)} · {d.timezone}</p>}
            {canEdit && last?.status === 'failed' && <p className="sc-recovery">先检查{d.kind === 'inspect' ? '巡检范围' : '提醒设置'}，修正后可立即运行一次。不会改动下次排期。</p>}
            {d.end_at && <p>结束时间 · {when(d.end_at, d.timezone)} · {d.timezone}</p>}
            {pending?.plan.id === plan.id ? <div className="sc-action" role="group" aria-label="确认计划操作">
              <p>{error ? '可用同一请求重试，也可取消重试并刷新列表核对。' : impact(pending)}</p>
              <button type="button" className="p2p-btn" disabled={write} onClick={() => { setPending(undefined); if (error) void refresh() }}>{error ? '取消重试' : '取消'}</button>
              <button type="button" className="p2p-btn p2p-btn--primary" disabled={write} onClick={() => void apply(pending)}>{write ? '正在处理…' : error ? '重试原请求' : '确认' + controls[pending.action]}</button>
            </div> : <div className="sc-action">
              {canEdit && <button type="button" className="p2p-btn" disabled={locked || stale} onClick={() => setEditing(plan)}>编辑</button>}
              {actions(plan).map(a => <button key={a} type="button" className="p2p-btn" data-command={a} disabled={locked || stale || a === 'run' && view.paused} onClick={() => ask(plan, a)}>{controls[a]}</button>)}
            </div>}
            <RunHistory key={plan.last_run?.id ?? 'empty'} api={api} plan={plan}/>
          </div>}
          </article>
        </Fragment>
      })}</div>
    </section>
    {editing && <ScheduleDialog plan={editing === 'new' ? undefined : editing} onClose={saved => {
      setEditing(undefined)
      if (saved) { setQuery(''); setFilter('current'); expand(saved.id); setNote('已保存 · ' + saved.draft.title) }
      void refresh()
    }}/>}
  </PluginPage>
}
