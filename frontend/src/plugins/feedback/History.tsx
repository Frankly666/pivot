import { useEffect, useState } from 'react'
import { Inbox, LoaderCircle, RefreshCw } from 'lucide-react'
import type { FeedbackItem } from '../../contracts/feedback'
import { feedbackReasonLabel } from '../../contracts/feedback'
import { PageNotice, PluginState, StatusDot, type StatusTone } from '../shared/PluginPage'
import { api, device } from './input'

type PreviewImage = (url: string, trigger: HTMLButtonElement) => void

const labels = { pending: '待分析', processing: '处理中', verifying: '待验证', resolved: '已解决' }
const tones: Record<FeedbackItem['status'], StatusTone> = {
  pending: 'neutral', processing: 'accent', verifying: 'wait', resolved: 'ok',
}

function Original({ id, index, preview }: { id: string; index: number; preview: PreviewImage }) {
  const [url, setUrl] = useState('')
  const [failed, setFailed] = useState(false)
  const [attempt, retry] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    let src = ''
    api.feedbackImage(device(), id, index, controller.signal).then(blob => {
      if (!controller.signal.aborted) {
        src = URL.createObjectURL(blob)
        setUrl(src)
        setFailed(false)
      }
    }).catch(() => { if (!controller.signal.aborted) setFailed(true) })
    return () => { controller.abort(); if (src) URL.revokeObjectURL(src) }
  }, [id, index, attempt])
  if (failed) return <button type="button" className="fb-original fb-original--failed" aria-label={`重新加载原图 ${index + 1}`}
    onClick={() => { setFailed(false); retry(n => n + 1) }}>
    <RefreshCw size={16} aria-hidden /><span>加载失败</span>
  </button>
  return <button type="button" className="fb-original" aria-label={`查看原图 ${index + 1}`} disabled={!url}
    onClick={event => preview(url, event.currentTarget)}>
    {url ? <img src={url} alt="" /> : <LoaderCircle size={16} className="p2p-spin" aria-hidden />}
  </button>
}

export function FeedbackHistory({ preview }: { preview: PreviewImage }) {
  const [rows, setRows] = useState<FeedbackItem[]>()
  const [page, setPage] = useState(0)
  const [failed, setFailed] = useState(false)
  const [expanded, setExpanded] = useState('')
  const [attempt, retry] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    let timer: number
    async function load() {
      try {
        const items = await api.feedbackHistory(device(), page * 20, controller.signal)
        if (controller.signal.aborted) return
        setRows(items)
        setFailed(false)
      } catch {
        if (!controller.signal.aborted) setFailed(true)
      }
      if (!controller.signal.aborted) timer = window.setTimeout(load, 15000)
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [page, attempt])
  function move(delta: number) {
    setRows(undefined)
    setPage(page + delta)
    setExpanded('')
  }

  return <section className="fb-history" aria-busy={!rows && !failed}>
    <small>此浏览器提交的反馈</small>
    {failed && !rows && <PluginState compact variant="error" title="暂时无法读取，点击重试"
      description="请检查连接后重试，已提交的反馈不会丢失。" onRetry={() => retry(attempt + 1)} retryLabel="重试" />}
    {!failed && !rows && <PluginState compact variant="loading" title="正在读取…" />}
    {failed && rows && <PageNotice tone="danger" role="alert"
      action={<button type="button" className="p2p-btn" onClick={() => retry(attempt + 1)}>重试</button>}>
      暂时无法读取，已显示上次读取结果。
    </PageNotice>}
    {rows?.length === 0 && !failed && <PluginState compact variant="empty" icon={Inbox}
      title={page ? '已到最后一页' : '还没有提交过反馈'}
      description={page ? '返回上一页查看较早的反馈。' : '提交后，处理进度会显示在这里。'} />}
    {rows?.map(item => {
      const notice = [
        feedbackReasonLabel(item.reason_code),
        item.post_uncertain && item.reason_code !== 'reconcile_pending' ? '发布结果待核对' : '',
      ].filter(Boolean).join(' · ')
      return <article key={item.id}>
        <button type="button" className="fb-row" aria-expanded={expanded === item.id}
          onClick={() => setExpanded(expanded === item.id ? '' : item.id)}>
          <span className="fb-row__main"><strong>{item.title || item.description.trim() || '截图反馈'}</strong>
            <small>{new Date(item.created_at).toLocaleString('zh-CN')}{item.count > 0 && ` · ${item.count} 张截图`}
              {item.issue && ` · #${item.issue}`}{notice && ` · ${notice}`}{!notice && item.retrying && ' · 将自动重试'}</small>
          </span>
          <StatusDot tone={tones[item.status]} className="fb-status" data-status={item.status}>{labels[item.status]}</StatusDot>
        </button>
        {expanded === item.id && <div className="fb-detail">
          {item.description && <p>{item.description}</p>}
          {Array.from({ length: item.count }, (_, index) =>
            <Original key={index} id={item.id} index={index} preview={preview} />)}
        </div>}
      </article>
    })}
    {page > 0 && <button type="button" className="p2p-btn fb-page" onClick={() => move(-1)}>上一页</button>}
    {rows?.length === 20 && <button type="button" className="p2p-btn fb-page" onClick={() => move(1)}>下一页</button>}
  </section>
}
