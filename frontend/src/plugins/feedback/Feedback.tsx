import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, History, ImagePlus, LoaderCircle, LockKeyhole, Plus, X } from 'lucide-react'
import { TransportError } from '../../lib/transport'
import { PageNotice } from '../shared/PluginPage'
import { api, clipboardImages, device, encode, randomId, validate } from './input'
import { FeedbackHistory } from './History'
import { isPlainEnterSubmit } from '../../features/mission/keyboardIntent'
import { useBodyFlag } from '../../ui/surfaceState'
import './feedback.css'

interface Picture { file: File; url: string }

export default function Feedback({ close }: { close: (message?: string) => void }) {
  useBodyFlag('modalOpen', true)
  const dialog = useRef<HTMLDialogElement>(null)
  const historyNav = useRef<HTMLButtonElement>(null)
  const previewTrigger = useRef<HTMLButtonElement>(null)
  const picker = useRef<HTMLInputElement>(null)
  const composing = useRef(false)
  const command = useRef('')
  const pending = useRef(false)
  const urls = useRef(new Set<string>())
  const [busy, setBusy] = useState(false)
  const [history, setHistory] = useState(false)
  const [description, setDescription] = useState('')
  const [images, setImages] = useState<Picture[]>([])
  const [preview, setPreview] = useState('')
  const [error, setError] = useState('')
  const [dragging, setDragging] = useState(false)

  useEffect(() => {
    const element = dialog.current!
    const active = urls.current
    element.showModal()
    return () => {
      element.close()
      active.forEach(url => URL.revokeObjectURL(url))
      active.clear()
    }
  }, [])

  function change() {
    command.current = ''
    setError('')
  }

  function add(files: File[]) {
    if (!files.length || pending.current || history || preview) return
    const error = validate([...images.map(image => image.file), ...files])
    if (error) return setError(error)
    change()
    const next = files.map(file => {
      const url = URL.createObjectURL(file)
      urls.current.add(url)
      return { url, file }
    })
    setImages([...images, ...next])
  }

  function remove(url: string) {
    change()
    urls.current.delete(url)
    URL.revokeObjectURL(url)
    setImages(images.filter(image => image.url !== url))
  }

  function showPreview(url: string, trigger: HTMLButtonElement) {
    previewTrigger.current = trigger
    setPreview(url)
  }

  function showHistory(next: boolean) {
    setHistory(next)
    requestAnimationFrame(() => historyNav.current?.focus({ preventScroll: true }))
  }

  const ready = Boolean(images.length || description.trim())
  async function submit() {
    if (pending.current || !ready) return
    pending.current = true
    setBusy(true)
    setError('')
    try {
      command.current ||= randomId()
      const encoded = await Promise.all(images.map(image => encode(image.file)))
      await api.submitFeedback(device(), { command: command.current, description, images: encoded }, AbortSignal.timeout(45000))
      close('反馈已收到')
    } catch (reason) {
      pending.current = false
      setBusy(false)
      setError(reason instanceof TransportError && [409, 413, 422].includes(reason.status)
        ? reason.message : '暂未收到保存回执，请重试。草稿已保留，不会重复提交。')
    }
  }

  function dismiss() {
    if (preview) {
      setPreview('')
      requestAnimationFrame(() => previewTrigger.current?.focus({ preventScroll: true }))
    }
    else if (!pending.current) close()
  }

  return <dialog ref={dialog} className="fb-panel p2p-dialog" aria-labelledby="fb-heading"
    onCancel={e => { e.preventDefault(); dismiss() }}
    onKeyDown={e => e.stopPropagation()}
    onPaste={e => {
      const files = clipboardImages(e.clipboardData)
      if (!files.length) return
      e.preventDefault()
      e.stopPropagation()
      add(files)
    }}
    onDragOver={e => {
      if (!e.dataTransfer.types.includes('Files')) return
      e.preventDefault()
      if (!busy && !history && !preview) setDragging(true)
    }}
    onDragLeave={e => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false) }}
    onDrop={e => { e.preventDefault(); e.stopPropagation(); setDragging(false); add(Array.from(e.dataTransfer.files)) }}>
    <div className="fb-inner" inert={!!preview} data-history={history}>
      <header>
        {history && <button type="button" ref={historyNav} className="p2p-btn p2p-btn--ghost p2p-btn--icon fb-back"
          aria-label="返回填写" onClick={() => showHistory(false)}><ArrowLeft size={16} /></button>}
        <h2 id="fb-heading">{history ? '我的反馈' : '反馈问题与建议'}</h2>
        {!history && <button type="button" ref={historyNav} className="p2p-btn p2p-btn--ghost fb-history-link"
          disabled={busy} onClick={() => showHistory(true)}><History size={16} />我的反馈</button>}
        <button type="button" className="p2p-btn p2p-btn--ghost p2p-btn--icon fb-close" disabled={busy}
          aria-label="关闭反馈" onClick={dismiss}><X size={16} /></button>
      </header>
      {history ? <FeedbackHistory preview={showPreview} /> : <>
        <input hidden ref={picker} type="file" multiple accept="image/png,image/jpeg" aria-label="选择截图"
          onChange={e => { add(Array.from(e.target.files || [])); e.target.value = '' }} />
        <div className="fb-images" data-drag={dragging}>
          {images.map(({ url }, i) => <div className="fb-thumb" key={url}>
            <button type="button" className="fb-thumb__view" onClick={event => showPreview(url, event.currentTarget)}
              aria-label={`预览截图 ${i + 1}`}><img src={url} alt="" /></button>
            <button type="button" className="fb-remove" disabled={busy} onClick={() => remove(url)}
              aria-label={`删除截图 ${i + 1}`}><X size={14} /></button>
          </div>)}
          {images.length < 6 && <button type="button" className={images.length ? 'p2p-btn fb-add' : 'p2p-btn fb-drop'}
            disabled={busy} aria-label={images.length ? '添加截图' : undefined} onClick={() => picker.current?.click()}>
            {images.length ? <><Plus size={16} />添加</> : <>
              <ImagePlus size={16} strokeWidth={1.6} aria-hidden />
              <span>{dragging ? '松开添加截图' : <>粘贴、拖入或<b>选择截图</b></>}</span>
              <small>PNG / JPEG · 最多 6 张，共 12 MB</small>
            </>}
          </button>}
        </div>
        <textarea value={description} aria-label="描述" maxLength={4000} disabled={busy}
          title="Enter 提交 · Shift+Enter 换行" aria-keyshortcuts="Enter"
          placeholder="遇到了什么问题，或有什么建议？"
          onCompositionStart={() => { composing.current = true }}
          onCompositionEnd={() => { composing.current = false }}
          onChange={e => { change(); setDescription(e.target.value) }}
          onKeyDown={e => {
            if (!isPlainEnterSubmit({
              key: e.key,
              shiftKey: e.shiftKey,
              repeat: e.repeat,
              isComposing: e.nativeEvent.isComposing,
              composing: composing.current,
              keyCode: e.keyCode || e.nativeEvent.keyCode,
            })) return
            if (busy || !ready) return
            e.preventDefault()
            void submit()
          }} />
        {error && <PageNotice tone="danger" role="alert" className="fb-error">{error}</PageNotice>}
        <footer>
          <span><LockKeyhole size={16} aria-hidden />仅提交所填内容，请遮挡敏感信息</span>
          <button type="button" className="p2p-btn p2p-btn--primary fb-submit" disabled={busy || !ready} onClick={submit}>
            {busy && <LoaderCircle size={16} className="p2p-spin" aria-hidden />}
            {busy ? '保存中…' : '提交反馈'}
          </button>
        </footer>
      </>}
    </div>
    {preview && <button type="button" className="fb-preview" aria-label="关闭预览" autoFocus onClick={dismiss}>
      <img src={preview} alt="截图原图" /><X size={16} />
    </button>}
  </dialog>
}
