import { useContext, useEffect, useId, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { createPortal } from 'react-dom'
import { ArrowLeft, ArrowRight, Check, Clock3, Loader2, X } from 'lucide-react'
import type { ScheduleDraft, SchedulePlan } from '../../contracts/schedules'
import { TransportError } from '../../lib/transport'
import { useSharedTransport } from '../../entities/conversation/conversationTransport'
import { keepDialogFocus } from '../../ui/keepDialogFocus'
import { CraftSelect } from '../../ui/CraftSelect'
import { isPlainEnterSubmit } from '../mission/keyboardIntent'
import { PageNotice } from '../../plugins/shared/PluginPage'
import { dayNames, editor, requestId, ruleLabel, scheduleError, toDraft, watches, when, type Editor } from './schedule'
import { ScheduleTasks } from '../../ui/ScheduleTasks'
import { refreshScheduleUnread } from './useSchedulesUnread'
import { seedEditor } from './scheduleText'
import { useBodyFlag } from '../../ui/surfaceState'
import './schedules.css'

type Props = {
  plan?: SchedulePlan
  seed?: string
  onClose: (saved?: SchedulePlan) => void
}

function draftSummary(d: ScheduleDraft, label: string) {
  if (d.kind === 'reminder') return d.body
  return label + ' · ' + watches[d.watch!]
}

const zones = (Intl.supportedValuesOf?.('timeZone') ?? ['Asia/Shanghai']).concat('UTC').map(z => <option key={z} value={z} />)

type Stage = { draft: ScheduleDraft; runs: string[]; token: string; retained: boolean }

export default function ScheduleDialog({ plan, seed, onClose }: Props) {
  useBodyFlag('modalOpen', true)
  const items = useContext(ScheduleTasks)
  const repos = [...new Set(items.flatMap(i => i.repo ? [i.repo] : []))].sort()
  const api = useSharedTransport()
  const [form, update] = useState(() => seed ? seedEditor(seed) : editor(plan?.draft))
  const [review, setReview] = useState<Stage>()
  const [saved, setSaved] = useState<SchedulePlan>()
  const [busy, setBusy] = useState(false)
  const [uncertain, setUncertain] = useState(false)
  const [conflict, setConflict] = useState(false)
  const [error, setError] = useState('')
  const ref = useRef<HTMLDialogElement>(null)
  const active = useRef<AbortController | null>(null)
  const title = useRef<HTMLHeadingElement>(null)
  const heading = useId()
  const scopeOptions = [
    { value: 'all', title: '整个工作区' },
    ...repos.map(r => ({ value: 'repo:' + r, title: '项目 · ' + r })),
    ...items.map(i => ({ value: 'task:' + i.id, title: i.goal.slice(0, 48) + ' · ' + i.id })),
  ]
  // The board snapshot may cover only recent tasks. Keep a previous binding
  // without inferring deletion or silently falling back to workspace scope.
  const binding = plan?.draft.kind === 'inspect' ? editor(plan.draft).scope : ''
  if (binding && !scopeOptions.some(o => o.value === binding)) {
    scopeOptions.push({ value: binding, title: '原绑定 · ' + binding.slice(5) })
  }
  const scope = scopeOptions.find(o => o.value === form.scope)
  const edit = (patch: Partial<Editor>) => {
    update(f => ({ ...f, ...patch }))
    setError('')
    setReview(undefined)
  }
  useLayoutEffect(() => {
    const modal = ref.current!
    modal.showModal()
    return () => { active.current?.abort(); modal.close() }
  }, [])
  useEffect(() => { title.current?.focus({ preventScroll: true }) }, [review, saved])
  const close = () => { if (!active.current) onClose(saved) }
  const kind = form.kind === 'inspect' ? '状态巡检' : '站内提醒'
  const submit = async (ev: FormEvent) => {
    ev.preventDefault()
    ev.stopPropagation()
    if (active.current || saved || conflict) return
    const run = new AbortController()
    active.current = run
    setBusy(true)
    setError('')
    const timeout = window.setTimeout(() => run.abort(), 15000)
    try {
      if (!review) {
        if (form.kind === 'inspect' && !scope) throw new Error('请先从当前工作区选择要巡检的范围。')
        const draft = toDraft(form)
        const { next_runs } = await api.previewSchedule(draft, run.signal)
        if (!next_runs?.length) throw new Error('没有可运行的时间，请调整频率或结束时间。')
        const old = plan?.draft
        const sameTarget = old?.kind === draft.kind && old.watch === draft.watch &&
          (old.repo ?? null) === draft.repo && (old.task_id ?? null) === draft.task_id
        if (draft.kind === 'inspect' && !sameTarget && next_runs.length < 2) {
          throw new Error('巡检首次只记录基线，请延长结束时间，至少保留两次运行。')
        }
        // Edits to content alone must not reset an interval or resurrect a skipped slot.
        const retained = !!(plan?.state === 'active' && plan.next_run_at && old &&
          old.timezone === draft.timezone && ruleLabel(old.schedule) === ruleLabel(draft.schedule) &&
          new Date(old.end_at ?? 0).getTime() === new Date(draft.end_at ?? 0).getTime())
        setReview({ draft, runs: retained ? [plan!.next_run_at!] : next_runs, retained, token: requestId() })
      } else {
        const result = await api.saveSchedule(review.draft, review.token, run.signal, plan)
        refreshScheduleUnread()
        setSaved(result)
      }
    } catch (cause) {
      const status = cause instanceof TransportError ? cause.status : 0
      setConflict(status === 409)
      setUncertain(!!review && (!status || status >= 500))
      setError(!review && cause instanceof Error && cause.name === 'Error' ? cause.message : scheduleError(cause, !!review))
    } finally {
      clearTimeout(timeout)
      active.current = null
      setBusy(false)
    }
  }
  const frequency = form.type
  const field = (key: 'title' | 'body' | 'timezone' | 'minutes' | 'at' | 'end') =>
    ({ value: form[key], onChange: (e: { target: { value: string } }) => edit({ [key]: e.target.value }) })
  const step = saved ? 'saved' : review ? 'verify' : 'edit'
  const paused = plan?.state === 'paused'
  return createPortal(<dialog className="sc-modal sc-ui p2p-dialog" ref={ref} data-schedule-editor={step} aria-labelledby={heading}
    onCancel={e => { e.preventDefault(); close() }}
    onKeyDown={e => {
      e.stopPropagation()
      if (e.key === 'Enter' && e.repeat && review) e.preventDefault()
      if (e.key === 'Escape' && !e.nativeEvent.isComposing && e.keyCode !== 229) { e.preventDefault(); close() }
      else keepDialogFocus(e)
    }}>
    <form onSubmit={submit} aria-busy={busy}>
      <header className="sc-head">
        <h2 tabIndex={-1} id={heading} ref={title}>{saved ? '计划已保存' : review ? '核对计划' : plan ? '编辑计划' : '新建计划'}</h2>
        <button type="button" className="p2p-btn p2p-btn--ghost p2p-btn--icon sc-icon" aria-label="关闭计划"
          onClick={close} disabled={busy}><X size={16} aria-hidden /></button>
      </header>
      <div className="sc-content" key={step}>
        {saved ? <div role="status" className="sc-check">
          <span className="sc-check__icon" aria-hidden="true"><Check size={16} /></span>
          <strong>{saved.draft.title}</strong>
          <p>{saved.state === 'paused' ? '仍处于暂停状态。' : saved.next_run_at ? '下次运行：' + when(saved.next_run_at, saved.draft.timezone) + ' · ' + saved.draft.timezone : '当前没有下次运行时间。'}</p>
          <p>在「定时任务」查看历史和站内通知。</p>
        </div> : review ? <>
          <h3>{review.draft.title}</h3>
          <dl className="sc-summary">
            <dt>{kind}</dt><dd>{draftSummary(review.draft, scope?.title ?? form.scope)}</dd>
            <dt>执行频率</dt><dd>{ruleLabel(review.draft.schedule)}</dd>
            <dt>时区</dt><dd>{review.draft.timezone}</dd>
            <dt>通知</dt><dd>{form.kind === 'inspect' ? '首次只记录基线，之后仅在匹配变化或首次读取失败时站内提醒。' : '到点发送站内提醒，不派发工作任务。'}</dd>
            <dt>结束</dt><dd>{frequency === 'once' ? '运行一次后结束' : review.draft.end_at ? when(review.draft.end_at, review.draft.timezone) : '持续，直到暂停或归档'}</dd>
          </dl>
          <section className="sc-next"><strong><Clock3 size={16} aria-hidden />{paused ? '如现在恢复，预计运行时间' : review.retained ? '沿用原排期 · 下次运行' : '预计运行时间'}</strong>
            {review.runs.map(t => <time key={t} dateTime={t}>{when(t, review.draft.timezone)}</time>)}
          </section>
          <p>{paused ? '保存后仍暂停，需手动恢复。' : '以确认时仍有效的排期为准。浏览器可关闭，Pivot 服务需保持在线。'}</p>
        </> : <fieldset className="sc-fields" disabled={busy}>
          {seed && <div className="sc-source"><span>来自工作区 · 请核对预填项</span><p>{seed}</p></div>}
          <div className="sc-kinds" role="group" aria-label="计划类型">
            {(['reminder', 'inspect'] as const).map(id => <button key={id} type="button" className="p2p-btn" aria-pressed={form.kind === id}
              onClick={() => edit(id === 'inspect' && form.type === 'once' ? { kind: id, type: '', at: '' } : { kind: id })}>{id === 'reminder' ? '站内提醒' : '状态巡检'}</button>)}
          </div>
          <label>计划名称<input required maxLength={80} placeholder="例如：发布前检查" {...field('title')} /></label>
          {form.kind === 'reminder' ? <label>提醒内容<textarea required rows={2} maxLength={1200}
            title="Enter 下一步 · Shift+Enter 换行" aria-keyshortcuts="Enter"
            placeholder="只提醒你，不会派发任务" {...field('body')}
            onKeyDown={e => {
              if (!isPlainEnterSubmit({
                key: e.key,
                shiftKey: e.shiftKey,
                repeat: e.repeat,
                isComposing: e.nativeEvent.isComposing,
                keyCode: e.keyCode || e.nativeEvent.keyCode,
              })) return
              if (busy) return
              e.preventDefault()
              e.currentTarget.form?.requestSubmit()
            }} /></label>
            : <>
              <div className="sc-field"><span>巡检范围</span><CraftSelect
                required
                ariaLabel="巡检范围"
                placeholder="选择工作区、项目或任务卡"
                value={scope?.value ?? ''}
                options={scopeOptions.map(o => ({ value: o.value, label: o.title }))}
                onChange={next => edit({ scope: next })}
              /></div>
              {!scope && form.scope && <p role="alert">当前列表中没有匹配项「{form.scope.slice(5)}」，请重新选择范围。</p>}
              <div className="sc-field"><span>关注变化</span><CraftSelect
                required
                ariaLabel="关注变化"
                placeholder="请选择"
                value={form.watch}
                options={Object.entries(watches).map(([key, label]) => ({ value: key, label }))}
                onChange={next => edit({ watch: next as Editor['watch'] })}
              /></div>
              <p>只读取已有任务状态，不会派发新任务。首次建立基线，之后有变化才提醒。</p>
            </>}
          <div className="sc-pair">
            <div className="sc-field"><span>频率</span><CraftSelect
              required
              ariaLabel="频率"
              placeholder="请选择"
              value={frequency}
              options={[
                ...(form.kind === 'reminder' ? [{ value: 'once', label: '仅一次' }] : []),
                { value: 'interval', label: '每隔一段时间' },
                { value: 'daily', label: '每天' },
                { value: 'weekly', label: '每周' },
              ]}
              onChange={next => {
                const type = next as Editor['type']
                edit({ type, at: (type === 'once' || frequency === 'once') ? '' : form.at })
              }}
            /></div>
            {frequency === 'interval' ? <label>间隔（分钟）<input required type="number" step={1} min={15} max={43200} {...field('minutes')} /></label>
              : frequency && <label>运行时间<input required type={frequency === 'once' ? 'datetime-local' : 'time'} {...field('at')} /></label>}
          </div>
          {frequency === 'weekly' && <div className="sc-days" role="group" aria-label="每周运行日">
            {dayNames.map((day, i) => {
              const has = form.weekdays.includes(i + 1)
              return <button type="button" key={day} className="p2p-btn" aria-label={'周' + day} aria-pressed={has}
                onClick={() => edit({ weekdays: has ? form.weekdays.filter(d => d !== i + 1) : [...form.weekdays, i + 1] })}>{day}</button>
            })}
          </div>}
          <div className="sc-pair">
            <label>时区<input required list={heading + '-zones'} spellCheck={false} {...field('timezone')} /></label>
            <datalist id={heading + '-zones'}>{zones}</datalist>
            {frequency && frequency !== 'once' && <label>结束时间（可选）<input type="datetime-local" {...field('end')} /></label>}
          </div>
          <p>所有时间按所选时区计算。只会在 Pivot 站内通知。</p>
        </fieldset>}
      </div>
      {error && <PageNotice tone="danger" role="alert" className="sc-error">{error}</PageNotice>}
      <footer>
        {review && !saved && !uncertain && !conflict && <button type="button" className="p2p-btn" disabled={busy}
          onClick={() => { setReview(undefined); setError('') }}><ArrowLeft size={16} aria-hidden />返回修改</button>}
        {saved || conflict ? <button type="button" className="p2p-btn p2p-btn--primary" onClick={close}>{saved ? '完成' : '关闭并重新核对'}</button>
          : <button key={step} type="submit" className="p2p-btn p2p-btn--primary" disabled={busy}
            onClick={e => { if (e.detail > 1) e.preventDefault() }}>
            {busy ? <Loader2 className="p2p-spin" size={16} aria-hidden /> : review ? <Check size={16} aria-hidden /> : null}
            {busy ? '处理中…' : uncertain ? '重试原请求' : !review ? '预览计划' : plan ? '确认保存' : '确认创建'}
            {!busy && !review && <ArrowRight size={16} aria-hidden />}
          </button>}
      </footer>
    </form>
  </dialog>, document.body)
}
