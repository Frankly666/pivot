import { useEffect, useState } from 'react'
import { Image as ImageIcon, Inbox } from 'lucide-react'
import type { FeedbackItem } from '../../contracts/feedback'
import { feedbackReasonLabel } from '../../contracts/feedback'
import { api, device } from './input'

type PreviewImage = (url: string, trigger: HTMLButtonElement) => void

const labels = { pending: '待分析', processing: '处理中', verifying: '待验证', resolved: '已解决' }

function Original({ id, index, preview }: { id: string; index: number; preview: PreviewImage }) {
  const [url, setUrl] = useState('')
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    let src = ''
    api.feedbackImage(device(), id, index, controller.signal).then(blob => {
      if (!controller.signal.aborted) {
        src = URL.createObjectURL(blob)
        setUrl(src)
      }
    }).catch(() => { if (!controller.signal.aborted) setFailed(true) })
    return () => { controller.abort(); if (src) URL.revokeObjectURL(src) }
  }, [id, index])
  return <button className="fb-original" aria-label={`查看原图 ${index + 1}`} disabled={!url} onClick={event => preview(url, event.currentTarget)}>
    {url ? <img src={url} alt="" /> : failed ? '加载失败' : <ImageIcon size={16} />}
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

  return <section className="fb-history">
    <small>此浏览器提交的反馈</small>
    {failed && <button onClick={() => retry(attempt + 1)}>暂时无法读取，点击重试</button>}
    {!failed && !rows && <p>正在读取…</p>}
    {rows?.length === 0 && <div className="fb-empty"><Inbox size={28} />{page ? '已到最后一页' : '还没有提交过反馈'}</div>}
    {rows?.map(item => {
      const notice = [
        feedbackReasonLabel(item.reason_code),
        item.post_uncertain && item.reason_code !== 'reconcile_pending' ? '发布结果待核对' : '',
      ].filter(Boolean).join(' · ')
      return <article key={item.id}>
      <button className="fb-row" aria-expanded={expanded === item.id} onClick={() => setExpanded(expanded === item.id ? '' : item.id)}>
        <span><strong>{item.title || item.description.trim() || '截图反馈'}</strong>
          <small>{new Date(item.created_at).toLocaleString('zh-CN')}{item.count > 0 && ` · ${item.count} 张截图`}
            {item.issue && ` · #${item.issue}`}{notice && ` · ${notice}`}{!notice && item.retrying && ' · 将自动重试'}</small>
        </span>
        <span data-status={item.status}>{labels[item.status]}</span>
      </button>
      {expanded === item.id && <div className="fb-detail">
        {item.description && <p>{item.description}</p>}
        {Array.from({ length: item.count }, (_, index) =>
          <Original key={index} id={item.id} index={index} preview={preview} />)}
      </div>}
    </article>
    })}
    {page > 0 && <button onClick={() => move(-1)}>上一页</button>}
    {rows?.length === 20 && <button onClick={() => move(1)}>下一页</button>}
  </section>
}
