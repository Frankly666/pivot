import { previewPrompt, type PromptPreview } from './PromptBubble'
import './OrcaComposerMobile.css'
// Chat-only styles stay out of the board entry and are loaded with the composer.
import '../../styles/orca-native-chat.chat.css'
import '../../styles/orca-native-chat.css'
import type { WorkerChoice } from './WorkerModel'
import { lazy, Suspense, useSyncExternalStore, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { PriorityPicker, type PrioritySelection } from './PriorityPicker'
import { createChatDrafts } from './chatDrafts'
import { privateCommand, reviewDraft } from '../../lib/capabilityDraft'
import { SurfacePlaceholder } from '../../ui/SurfacePlaceholder'
import { isPlainEnterSubmit } from './keyboardIntent'
import { type KernelTransport } from '../../lib/transport'
import { isRestrictedCloud } from '../../lib/cloud'
import { registerGlobalComposerFocus, restoreGlobalDispatchFocus } from './globalDispatch'
import { scheduleCommand } from '../schedules/scheduleText'
import { skillCommand } from '../../plugins/capabilities/skillCommand'
import { ArrowUp, BookOpen, Clock3, Ellipsis, Plus, SlidersHorizontal, Square, Upload, WifiOff } from 'lucide-react'
import { createTransientPreview, isImageAttachment, registerLocalPreview, revokeTransientPreview, toChatAttachment, type UploadingAttachmentPreview } from '../../ui/attachmentPreview'
import { ComposerAttachmentTray } from '../../ui/ChatMedia'
import { translate } from '@/i18n/orca-i18n-pivot'
import { pushProgressToast, updateProgressToast } from '../../ui/CraftToast'
import { ComposerSlashMenu, getSlashOptions } from './ComposerSlashMenu'
import { MachineOperationPanel } from './MachineOperationPanel'
import type { MachineOperationContext } from '../../contracts/machineOperations'

/* ── Composer: NativeChatComposerField + NativeChatComposerToolbar ──────────── */

// Keep the accessible menu implementation out of daily and task chat.
const ScheduleDialog = lazy(() => import('../schedules/ScheduleDialog'))
const ToolboxDialog = lazy(() => import('../../plugins/capabilities/ToolboxDialog'))
const WorkerModel = lazy(async () => ({ default: (await import('./WorkerModel')).WorkerModel }))

function dailyImageFile(file: File): boolean {
  if (file.type) return file.type === 'image/png' || file.type === 'image/jpeg'
  return /\.(png|jpe?g)$/i.test(file.name)
}

function dailyImageAttachment(file: { readonly media_type: string }): boolean {
  return file.media_type === 'image/png' || file.media_type === 'image/jpeg'
}

type ComposerControl = {
  readonly id: string
  readonly content: React.ReactNode
  readonly priority?: number
}

/** Orca's `NativeChatComposerToolbar` measure: data-compact, priority hide,
 * moreWidth, --composer-atomic-width, terminal overflow, ResizeObserver. */
function OrcaComposerToolbar({ left, right, primary }: {
  readonly left: readonly ComposerControl[]
  readonly right: readonly ComposerControl[]
  readonly primary: React.ReactNode
}) {
  const root = useRef<HTMLDivElement>(null)
  const primaryRef = useRef<HTMLDivElement>(null)
  const moreRef = useRef<HTMLDivElement>(null)
  const [layout, setLayout] = useState<{ compact: boolean; hidden: string[]; terminal: boolean }>({ compact: false, hidden: [], terminal: false })
  const [open, setOpen] = useState(false)
  const controls = [...left, ...right]
  const measureRef = useRef<() => void>(() => {})
  const lastMeasureRef = useRef<{ sig: string; available: number; open: boolean } | null>(null)
  const measure = useCallback(() => {
    const bar = root.current
    const available = bar?.clientWidth
    if (!bar || !available) return
    const sig = controls.map(item => item.id + ':' + item.priority).join('|')
    const prev = lastMeasureRef.current
    if (prev && prev.sig === sig && prev.available === available && prev.open === open) return
    lastMeasureRef.current = { sig, available, open }
    const nodes = Array.from(bar.querySelectorAll<HTMLElement>('[data-composer-control]'))
    const widths = new Map<string, number>()
    const gap = (element: Element | null): number => element ? Number.parseFloat(getComputedStyle(element).columnGap) || 0 : 0
    const leftGap = gap(bar.firstElementChild)
    const rightGap = gap(bar.lastElementChild)
    const groupGap = gap(bar)
    const primaryWidth = primaryRef.current?.getBoundingClientRect().width ?? 0
    const moreWidth = moreRef.current?.getBoundingClientRect().width ?? 0
    for (const node of nodes) widths.set(node.dataset.composerControl!, node.getBoundingClientRect().width)
    const required = (hidden: string[]): number => {
      const shown = (items: readonly ComposerControl[]) => items.filter((item) => !hidden.includes(item.id))
      const leading = shown(left), trailing = shown(right)
      const more = hidden.length > 0 || open
      return [...leading, ...trailing].reduce((sum, item) => sum + (widths.get(item.id) ?? 0), 0) +
        primaryWidth + (more ? moreWidth : 0) +
        Math.max(0, leading.length + Number(more) - 1) * leftGap +
        trailing.length * rightGap + (leading.length > 0 || more ? groupGap : 0)
    }
    let next: typeof layout = { compact: false, hidden: [], terminal: false }
    if (!open && required(next.hidden) <= available) {
      if (bar.dataset.terminal !== 'false') bar.dataset.terminal = 'false'
      if (bar.dataset.compact !== 'false') bar.dataset.compact = 'false'
    } else {
      if (bar.dataset.compact !== 'true') {
        bar.dataset.compact = 'true'
        for (const node of nodes) widths.set(node.dataset.composerControl!, node.getBoundingClientRect().width)
      }
      next = { compact: true, hidden: [], terminal: false }
      if (required(next.hidden) > available) {
        const candidates = controls.filter((item) => item.priority !== undefined && !next.hidden.includes(item.id))
          .sort((a, b) => a.priority! - b.priority!)
        for (const item of candidates) {
          if (required(next.hidden) <= available) break
          next.hidden.push(item.id)
        }
        next.terminal = required(next.hidden) > available
        const atomicWidth = Math.max(primaryWidth, moreWidth,
          ...controls.filter((item) => !next.hidden.includes(item.id)).map((item) => widths.get(item.id) ?? 0))
        const host = bar.closest<HTMLElement>('[data-composer-field]')
        if (host && host.style.getPropertyValue('--composer-atomic-width') !== `${atomicWidth}px`) host.style.setProperty('--composer-atomic-width', `${atomicWidth}px`)
      }
      if (bar.dataset.terminal !== String(next.terminal)) bar.dataset.terminal = String(next.terminal)
    }
    setLayout((previous) => previous.compact === next.compact &&
      previous.hidden.join() === next.hidden.join() && previous.terminal === next.terminal ? previous : next)
  }, [controls, left, right, open])
  measureRef.current = measure
  // Element sizes are observed below. A new JSX object alone need not reflow the toolbar.
  const signature = controls.map(item => item.id + ':' + item.priority).join('|')
  useLayoutEffect(() => {
    if (import.meta.env.MODE === 'test') { measureRef.current(); return }
    const frame = requestAnimationFrame(() => measureRef.current()); return () => cancelAnimationFrame(frame)
  }, [signature, open])
  useLayoutEffect(() => {
    const bar = root.current
    if (!bar) return
    let raf = 0
    let needObserve = false
    const scheduleMeasure = () => {
      if (raf) return
      raf = requestAnimationFrame(() => {
        raf = 0
        if (needObserve) {
          needObserve = false
          reobserve()
        }
        measureRef.current()
      })
    }
    const reobserve = () => {
      resize.disconnect()
      resize.observe(bar)
      const host = typeof bar.closest === 'function' ? bar.closest('[data-composer-field]') : null
      if (host) resize.observe(host)
      for (const node of bar.querySelectorAll<HTMLElement>('[data-composer-control]')) resize.observe(node)
      if (primaryRef.current) resize.observe(primaryRef.current)
      if (moreRef.current) resize.observe(moreRef.current)
    }
    const resize = new ResizeObserver(scheduleMeasure)
    const observe = () => {
      needObserve = true
      scheduleMeasure()
    }
    const mutations = new MutationObserver((records) => {
      if (records.some((record) => record.type === 'childList')) needObserve = true
      lastMeasureRef.current = null
      scheduleMeasure()
    })
    mutations.observe(bar, { childList: true, attributes: true, attributeFilter: ['aria-expanded'] })
    document.fonts?.addEventListener('loadingdone', observe)
    reobserve()
    return () => { if (raf) cancelAnimationFrame(raf); resize.disconnect(); mutations.disconnect(); document.fonts?.removeEventListener('loadingdone', observe) }
  }, [])
  const renderControl = (item: ComposerControl): React.ReactNode => {
    const hidden = layout.hidden.includes(item.id)
    return (
      <div key={item.id} data-composer-control={item.id} aria-hidden={hidden || undefined} inert={hidden || undefined}
        className={`inline-flex w-max shrink-0 ${hidden ? 'pointer-events-none invisible absolute' : ''}`}>{item.content}</div>
    )
  }
  const more = layout.hidden.length > 0 || open
  return (
    <div ref={root} data-composer-toolbar="" data-compact={layout.compact} data-terminal={layout.terminal}
      className="group/toolbar flex w-full items-center justify-between gap-2 text-chat-foreground-faint data-[terminal=true]:flex-wrap data-[terminal=true]:justify-end data-[terminal=true]:[&_[data-composer-primary-label]]:hidden data-[terminal=true]:[&_[data-composer-primary-icon]]:block data-[terminal=false]:[&_[data-composer-primary-icon]]:hidden data-[compact=true]:[&_[data-composer-label]]:invisible data-[compact=true]:[&_[data-composer-label]]:absolute data-[compact=true]:[&_[data-composer-label]]:w-max data-[compact=true]:[&_[data-composer-compact-icon]]:block data-[compact=false]:[&_[data-composer-compact-icon]]:hidden">
      <div className="flex shrink-0 items-center gap-0.5 group-data-[terminal=true]/toolbar:contents">
        {left.map(renderControl)}
        <div ref={moreRef} inert={!more || undefined} aria-hidden={!more || undefined}
          className={more ? 'inline-flex shrink-0' : 'pointer-events-none invisible absolute'}>
          <button type="button" aria-label={translate('components.native-chat.composer.moreControls', 'More chat controls')}
            aria-expanded={open} onClick={() => { setOpen((value) => !value) }}
            className="inline-flex size-6 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-accent-foreground">
            <Ellipsis aria-hidden className="size-4" />
          </button>
        </div>
        {open && layout.hidden.length > 0 ? (
          <div role="menu" className="absolute bottom-full left-0 z-30 mb-2 flex w-72 flex-col gap-2 rounded-md border border-border bg-popover p-2 text-popover-foreground shadow-floating">
            {controls.filter((item) => layout.hidden.includes(item.id)).map((item) => <div key={item.id} className="flex items-center">{item.content}</div>)}
          </div>
        ) : null}
      </div>
      <div data-composer-trailing="" className="ml-auto flex shrink-0 items-center gap-1.5 group-data-[terminal=true]/toolbar:contents">
        {right.map(renderControl)}
        <div ref={primaryRef} data-composer-primary="" className="inline-flex shrink-0">{primary}</div>
      </div>
    </div>
  )
}

export interface ComposerContext {
  todo?: { source: { id: string; project: string | null }; release(): void }
  priority?: PrioritySelection
  executorControl?: React.ReactNode
  drafts: ReturnType<typeof createChatDrafts>
  connected: boolean
  turnId?: string | null
  onReconnect?: () => void
  daily?: string
  modeControl?: React.ReactNode
  modePlaceholder?: string
  modeAriaLabel?: string
  conversationModelControl?: React.ReactNode
  choice?: WorkerChoice
  transport: KernelTransport
  scope: string
  machineOperation?: MachineOperationContext
}

export function OrcaComposer({ onSend, working, onStop, seed, composer }: {
  readonly composer?: ComposerContext
  readonly onSend: (text: string, handles?: readonly string[], preview?: PromptPreview) => Promise<unknown>
  readonly working: boolean
  readonly onStop?: () => void
  readonly seed?: string | null
}) {
  const textarea = useRef<HTMLTextAreaElement>(null)
  const composing = useRef(false)
  const stoppingRef = useRef<string | null>(null)
  const [stopRequest, setStopRequest] = useState<{ key: string; failed: boolean } | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const [local] = useState(createChatDrafts)
  const drafts = composer?.drafts ?? local
  const scope = composer?.scope ?? 'global'
  const { text: draft, files, uploading, error } = useSyncExternalStore(
    drafts.subscribe, () => drafts.read(scope), () => drafts.read(scope),
  )
  const privatePending = useRef(false)
  const [notice, setNotice] = useState<{ scope: string; text: string }>()
  const isPrivate = privateCommand(draft.trim())
  const turnKey = composer?.turnId ?? scope
  const stopState = working && stopRequest?.key === turnKey ? stopRequest : null
  const stopping = stopState?.failed === false
  const offline = composer?.connected === false
  const showOffline = offline && !composer?.daily
  const imagesOnly = !!composer?.daily && isRestrictedCloud()
  const filesAllowed = !imagesOnly || files.every(dailyImageAttachment)
  const hasContent = draft.trim().length > 0 || (files.length > 0 && filesAllowed)
  const issue = [
    error, imagesOnly && !filesAllowed && '云端 Daily 仅支持 PNG/JPEG 图片附件',
    composer?.choice?.error, composer?.choice?.unavailable && '所选模型已不可用，请重新选择或跟随默认',
    stopState?.failed && '停止失败，请重试',
  ].filter(Boolean).join(' · ')
  const state = showOffline ? 'offline' : stopping ? 'stopping' : uploading ? 'uploading' : issue ? 'error' : 'ready'
  const disabled = composer?.choice?.busy || uploading || offline
  const global = composer?.scope === 'global'
  const priority = global && !composer?.daily ? composer?.priority : undefined
  const todo = composer?.todo
  const canPackage = !!composer && !composer.daily && !todo
  const command = composer ? skillCommand(draft) : null
  const canSchedule = global && !composer?.daily && !todo
  const intentFor = (text: string) => composer && !composer.daily && (canSchedule || /^\/(?:定时|schedule)(?:\s|$)/i.test(text.trim()))
    ? scheduleCommand(text) : null
  const intent = intentFor(draft)
  const scheduleBlocked = !canSchedule || uploading || !!files.length
  const [schedule, openSchedule] = useState<{ text: string; seed: string }>()
  const [workshop, openWorkshop] = useState<{ scope: string; steps: string }>()
  const [machineOpen, setMachineOpen] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [uploadingItems, setUploadingItems] = useState<readonly UploadingAttachmentPreview[]>([])
  const dragDepth = useRef(0)
  const [slashIndex, setSlashIndex] = useState(0)
  const [slashDismissed, setSlashDismissed] = useState(false)
  const dailyCodex = !!composer?.daily && !isRestrictedCloud()
  const slashOptions = slashDismissed ? [] : getSlashOptions(draft, canPackage, canSchedule, dailyCodex)
  const activeSlash = slashOptions.length ? Math.min(slashIndex, slashOptions.length - 1) : 0
  useEffect(() => { setSlashDismissed(false); setSlashIndex(0) }, [draft])
  const restoreFrame = useRef<number | null>(null)
  useEffect(() => { if (todo) textarea.current?.focus({ preventScroll: true }) }, [todo?.source.id])
  const sendDisabled = disabled || composer?.choice?.unavailable || priority?.busy || !hasContent || !filesAllowed
  const inputDisabled = !!composer?.choice?.busy || uploading
  useEffect(() => {
    if (!global) return
    if (restoreFrame.current !== null && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(restoreFrame.current)
      restoreFrame.current = null
    }
    const focus = () => {
      const input = textarea.current
      if (!input || input === document.activeElement) return
      if (!input.closest('[data-board-drawer]') || !document.querySelector('[data-shockwave-layer]:not([hidden])')) {
        input.focus({ preventScroll: true })
        return
      }
      // Separate the initial toolbar measurement and the focus style recalculation.
      // The node check also covers an immediate close and a Strict Mode effect replay.
      const previous = document.activeElement
      requestAnimationFrame(() => {
        if (input.isConnected && !input.closest('[inert]') && document.activeElement === previous) {
          input.focus({ preventScroll: true })
        }
      })
    }
    const unregister = registerGlobalComposerFocus('global', focus)
    const drawer = textarea.current?.closest?.('[data-orca-chat-panel][data-right-drawer="global"]') ?? null
    return () => {
      unregister()
      if (drawer && drawer.isConnected === false) { restoreGlobalDispatchFocus(drawer); return }
      if (typeof requestAnimationFrame !== 'function') { restoreGlobalDispatchFocus(drawer); return }
      restoreFrame.current = requestAnimationFrame(() => {
        restoreFrame.current = null
        if (typeof document !== 'undefined' && document.querySelector?.('[data-orca-chat-panel][data-right-drawer="global"]')) return
        restoreGlobalDispatchFocus(drawer)
      })
    }
  }, [global])
  useEffect(() => { if (seed) drafts.update(scope, { text: seed }) }, [seed, drafts, scope])
  const fitDraft = useCallback(() => {
    const input = textarea.current
    if (!input) return
    if (!input.value && !input.style.height) return
    input.style.height = 'auto'
    input.style.height = input.scrollHeight + 'px'
  }, [])
  useLayoutEffect(fitDraft, [draft, fitDraft])
  useLayoutEffect(() => {
    const input = textarea.current
    if (!input) return
    let width = input.clientWidth
    const resize = new ResizeObserver(() => {
      if (width === input.clientWidth) return
      width = input.clientWidth
      fitDraft()
    })
    resize.observe(input)
    return () => resize.disconnect()
  }, [fitDraft])
  async function upload(file: File) {
    if (!composer || disabled || inputDisabled) return
    if (drafts.read(scope).files.length >= 4) {
      drafts.update(scope, { error: '最多添加 4 个附件。' })
      return
    }
    if (imagesOnly && !dailyImageFile(file)) {
      drafts.update(scope, { error: '云端 Daily 仅支持 PNG/JPEG 图片附件。' })
      return
    }
    const tempId = `up-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
    const isImage = isImageAttachment(file.type, file.name)
    const previewUrl = isImage ? createTransientPreview(file) : undefined
    setUploadingItems(prev => [...prev, { tempId, title: file.name, media_type: file.type, size: file.size, previewUrl, isImage }])
    drafts.update(scope, { uploading: true, error: '' })
    const toastId = pushProgressToast(`正在上传 ${file.name}`, 24)
    const tick = typeof window !== 'undefined'
      ? window.setTimeout(() => updateProgressToast(toastId, { progress: 74 }), 280)
      : undefined
    try {
      const result = await composer.transport.uploadAttachment(file, file.name, undefined, composer.daily)
      if (tick !== undefined) window.clearTimeout(tick)
      if (previewUrl || isImage) registerLocalPreview(result.handle, previewUrl ?? file)
      drafts.update(scope, { files: [...drafts.read(scope).files, result] })
      updateProgressToast(toastId, { text: `已附加 ${file.name}`, done: true, tone: 'ok' })
    } catch (cause) {
      if (tick !== undefined) window.clearTimeout(tick)
      revokeTransientPreview(previewUrl)
      const message = cause instanceof Error ? cause.message : '附件上传失败'
      drafts.update(scope, { error: message })
      updateProgressToast(toastId, { text: message, done: true, tone: 'danger' })
    } finally {
      setUploadingItems(prev => prev.filter(item => item.tempId !== tempId))
      drafts.update(scope, { uploading: false })
    }
  }
  const send = () => {
    if (disabled) return
    // Intercept before drafts.send clears files or the outbox receives anything.
    // Never interpret a task transcript, pasted attachment or server response.
    const current = drafts.read(scope)
    if (privateCommand(current.text.trim())) {
      if (privatePending.current) return
      if (!composer || !global || composer.daily || todo || current.uploading || current.files.length) {
        drafts.update(scope, { error: '请在主对话中单独发送能力声明，不带任务或附件。' })
        return
      }
      privatePending.current = true
      setNotice(undefined)
      drafts.update(scope, { error: '' })
      return reviewDraft(current.text.trim(), composer.transport.capabilityDraft, message => window.confirm(message))
        .then(result => {
          setNotice({ scope, text: result })
          if (!result.startsWith('已取消') && drafts.read(scope).text === current.text) drafts.update(scope, { text: '' })
        })
        .catch(cause => drafts.update(scope, { error: cause instanceof Error ? cause.message : '请重新核对私有草稿。' }))
        .finally(() => { privatePending.current = false })
    }
    const steps = composer ? skillCommand(current.text) : null
    if (steps !== null) {
      if (canPackage) openWorkshop({ scope, steps })
      return
    }
    const seed = intentFor(current.text)
    if (seed !== null) {
      if (canSchedule && !current.uploading && !current.files.length) openSchedule({ seed, text: current.text })
      return
    }
    if (!sendDisabled) return drafts.send(scope, (text, handles) =>
      onSend(text, handles, previewPrompt(textarea.current, files.map(file => file.title), files.map(file => toChatAttachment(file, composer?.daily)))))
  }
  const stop = async () => {
    if (!onStop || offline || stoppingRef.current === turnKey) return
    stoppingRef.current = turnKey
    setStopRequest({ key: turnKey, failed: false })
    try {
      await onStop()
      if (stoppingRef.current === turnKey) setStopRequest(null)
    } catch {
      if (stoppingRef.current === turnKey) setStopRequest({ key: turnKey, failed: true })
    } finally {
      if (stoppingRef.current === turnKey) stoppingRef.current = null
    }
  }
  const uploadFiles = (incoming: readonly File[]) => {
    const valid = incoming.filter(file => file.size > 0)
    if (!valid.length || !composer || disabled || inputDisabled) return
    const room = Math.max(0, 4 - drafts.read(scope).files.length)
    if (!room) { drafts.update(scope, { error: '最多添加 4 个附件。' }); return }
    void valid.slice(0, room).reduce((chain, file) => chain.then(() => upload(file)), Promise.resolve())
  }
  const selectSlash = (insert: string) => {
    drafts.update(scope, { text: insert, error: '' })
    setSlashDismissed(true)
    requestAnimationFrame(() => textarea.current?.focus({ preventScroll: true }))
  }
  const left: readonly ComposerControl[] = composer ? [
    { id: 'attach', content: <button type="button" disabled={disabled || command !== null || intent !== null || isPrivate} aria-label="上传附件" title={imagesOnly ? '上传 PNG/JPEG 图片' : '上传图片或文档'}
      className="pivot-attach" onClick={() => fileRef.current?.click()}><Plus size={17} strokeWidth={1.75} /></button> },
    ...(composer.modeControl ? [{ id: 'mode', content: composer.modeControl }] : []),
    ...(priority ? [{ id: 'priority', content: <PriorityPicker automatic label="本次任务优先级" disabled={disabled} {...priority} /> }] : []),
    ...(composer.executorControl ? [{ id: 'executor', content: composer.executorControl, priority: 1 }] : []),
  ] : []
  const right: readonly ComposerControl[] = composer?.conversationModelControl ? [
    { id: 'conversation-model', content: composer.conversationModelControl },
  ] : composer?.choice ? [
    { id: 'model', content:
      <Suspense fallback={<SurfacePlaceholder variant="inline" label="读取模型…" className="task-model" />}>
        <WorkerModel choice={composer.choice} offline={offline} />
      </Suspense> },
  ] : []
  const machineControl: ComposerControl | null = composer?.machineOperation && !composer.daily && !todo ? {
    id: 'machine', content: <button type="button" data-machine-trigger="" aria-label="机器操作" title="受控机器操作" className="inline-flex size-7 items-center justify-center rounded-full text-muted-foreground hover:bg-accent hover:text-accent-foreground" onClick={() => setMachineOpen(value => !value)} aria-expanded={machineOpen}><SlidersHorizontal size={14.5} strokeWidth={1.6} aria-hidden /></button>, priority: 2,
  } : null
  return (
    <div data-composer-field="" data-composer-state={state} className="@container/composer-field shrink-0 bg-chat-pane">
      <div className="native-chat-composer-gutter pt-2 pb-4">
        <div className="relative w-full mx-auto max-w-(--chat-content-max-width)">
          {slashOptions.length > 0 && (
            <ComposerSlashMenu
              options={slashOptions}
              activeIndex={activeSlash}
              onHover={setSlashIndex}
              onSelect={option => selectSlash(option.insert)}
            />
          )}
          <div data-native-chat-dock-pinned=""
            data-dragging={dragging ? 'true' : undefined}
            onPointerDown={event => {
              const target = event.target as HTMLElement | null
              if (!target || typeof target.closest !== 'function' || target.closest('button, input, textarea, select, a, [role="menu"], [role="listbox"]')) return
              event.preventDefault()
              textarea.current?.focus({ preventScroll: true })
            }}
            onDragEnter={event => {
              if (!composer || disabled || inputDisabled || !Array.from(event.dataTransfer?.types ?? []).includes('Files')) return
              event.preventDefault()
              dragDepth.current += 1
              setDragging(true)
            }}
            onDragOver={event => {
              if (!composer || disabled || inputDisabled || !Array.from(event.dataTransfer?.types ?? []).includes('Files')) return
              event.preventDefault()
              event.dataTransfer.dropEffect = 'copy'
            }}
            onDragLeave={() => {
              if (dragDepth.current <= 1) { dragDepth.current = 0; setDragging(false) }
              else dragDepth.current -= 1
            }}
            onDrop={event => {
              event.preventDefault()
              dragDepth.current = 0
              setDragging(false)
              uploadFiles(Array.from(event.dataTransfer?.files ?? []))
            }}
            className="group/composer relative border p-1.5 shadow-xs rounded-xl native-chat-composer-card border-chat-composer-border bg-chat-composer-surface [contain:paint]">
            {dragging && (
              <div className="composer-drop-scrim" aria-hidden="true">
                <span className="composer-drop-scrim__pill">
                  <Upload size={15} strokeWidth={1.6} />
                  <span>{imagesOnly ? '松开添加 PNG/JPEG 图片' : '松开即可添加为附件'}</span>
                </span>
              </div>
            )}
            <input hidden type="file" ref={fileRef} accept={imagesOnly ? 'image/png,image/jpeg,.png,.jpg,.jpeg' : '.png,.jpg,.jpeg,.txt,.md'} onChange={(event) => {
              const file = event.target.files?.[0]
              if (file) void upload(file)
              event.target.value = ''
            }} />
            {todo && <div data-todo-composer="" className="flex min-w-0 items-center justify-between gap-2 px-2 text-xs text-chat-foreground">
              <span className="truncate" title={todo.source.project ?? undefined}>待办 · {todo.source.project ?? '核对后发送'}</span>
              <button type="button" className="min-h-11 shrink-0 underline" onClick={todo.release}>返回原草稿</button>
            </div>}
            {(files.length > 0 || uploadingItems.length > 0) && (
              <ComposerAttachmentTray
                files={files}
                uploadingItems={uploadingItems}
                dailyThreadId={composer?.daily}
                onRemove={(handle) => drafts.update(scope, { files: files.filter((f) => f.handle !== handle) })}
              />
            )}
            {showOffline && <div className="pivot-warning orca-offline" role="status">
              <WifiOff aria-hidden size={14} /><span>连接中断，草稿保留</span>
              {composer?.onReconnect && <button type="button" onClick={composer.onReconnect}>重新连接</button>}
            </div>}
            {issue && <div className="pivot-warning" role="alert">{issue}</div>}
            {notice?.scope === scope && <p className="tb-command-note" role="status">{notice.text}</p>}
            {((uploading && !uploadingItems.length) || stopping) && <div className="pivot-warning" role="status">{stopping ? '正在停止…' : '正在上传…'}</div>}
            {intent !== null && <p className="tb-command-note" role="status">
              {!canSchedule ? '请在工作区快捷输入或总控对话创建计划，当前草稿保留。'
                : scheduleBlocked ? '计划不能携带附件，请先移除附件。草稿未发送。'
                  : '先核对计划，不派发任务。优先级和模型选择保留。'}
            </p>}
            {schedule && canSchedule && <Suspense fallback={<SurfacePlaceholder variant="pill" label="正在打开计划…" />}>
              <ScheduleDialog seed={schedule.seed} onClose={saved => {
                openSchedule(undefined)
                if (saved && drafts.read(scope).text === schedule.text) drafts.update(scope, { text: '' })
                requestAnimationFrame(() => textarea.current?.focus({ preventScroll: true }))
              }} />
            </Suspense>}
            {command !== null && <p className="tb-command-note" role="status">
              {canPackage ? '沉淀为技能 · 不发消息，不带附件' : '此命令仅用于全局或任务对话，当前草稿不会发送。'}
            </p>}
            {machineOpen && composer?.machineOperation && <MachineOperationPanel context={composer.machineOperation} onClose={() => setMachineOpen(false)} />}
            {composer && canPackage && workshop?.scope === scope && <Suspense fallback={<SurfacePlaceholder variant="pill" label="正在打开工具箱…" />}>
              <ToolboxDialog api={composer.transport} start="command" steps={workshop.steps} onClose={() => {
                openWorkshop(undefined)
                requestAnimationFrame(() => textarea.current?.focus({ preventScroll: true }))
              }} />
            </Suspense>}
            <div className="orca-entry">
              <div className="group/suggestion relative orca-text">
                <textarea ref={textarea} rows={1} value={draft} data-native-chat-composer-input=""
                  disabled={inputDisabled}
                  aria-disabled={inputDisabled || undefined}
                  aria-busy={uploading || undefined}
                  onChange={(event) => {
                    if (inputDisabled) return
                    setNotice(undefined); drafts.update(scope, { text: event.target.value, error: '' })
                  }}
                  onCompositionStart={() => { composing.current = true }}
                  onCompositionEnd={() => { composing.current = false }}
                  onBlur={() => { composing.current = false }}
                  onPaste={event => {
                    const pasted = Array.from(event.clipboardData?.files ?? []).filter(file => file.size > 0)
                    if (!pasted.length || !composer || disabled || inputDisabled) return
                    event.preventDefault()
                    uploadFiles(pasted)
                  }}
                  onKeyDown={(event) => {
                    if (disabled || inputDisabled) return
                    if (slashOptions.length > 0 && !event.nativeEvent.isComposing && !composing.current) {
                      if (event.key === 'ArrowDown') { event.preventDefault(); setSlashIndex((activeSlash + 1) % slashOptions.length); return }
                      if (event.key === 'ArrowUp') { event.preventDefault(); setSlashIndex((activeSlash + slashOptions.length - 1) % slashOptions.length); return }
                      if (event.key === 'Tab') { event.preventDefault(); selectSlash(slashOptions[activeSlash]!.insert); return }
                      if (event.key === 'Escape') { event.preventDefault(); setSlashDismissed(true); return }
                      if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); selectSlash(slashOptions[activeSlash]!.insert); return }
                    }
                    if (composer?.daily && working && onStop && event.key === 'Escape' && !slashOptions.length && !event.nativeEvent.isComposing && !composing.current && !event.defaultPrevented) {
                      event.preventDefault()
                      void stop()
                      return
                    }
                    if (isPlainEnterSubmit({
                      key: event.key,
                      shiftKey: event.shiftKey,
                      repeat: event.repeat,
                      isComposing: event.nativeEvent.isComposing,
                      composing: composing.current,
                      keyCode: event.keyCode || event.nativeEvent.keyCode,
                    })) {
                      event.preventDefault()
                      void send()
                    }
                  }}
                  aria-label={composer?.modeAriaLabel ?? (composer?.daily ? '输入问题' : global ? '发起对话' : '追问任务')} placeholder={composer?.modePlaceholder ?? (composer?.daily ? (imagesOnly ? '输入问题，或拖入 PNG/JPEG 图片…' : '输入问题，或拖入资料…') : global ? '描述目标，键入 / 使用快捷命令，或拖入资料…' : '补充要求或追问结果…')}
                  className="w-full bg-transparent px-2 py-1 text-sm outline-none min-h-12 max-h-[calc(8lh+0.5rem)] text-chat-foreground-strong placeholder:text-chat-foreground-faint overflow-y-auto scrollbar-sleek resize-none" />
              </div>
              <div className="orca-controls flex flex-wrap items-center gap-2 pt-0.5">
                <OrcaComposerToolbar left={machineControl ? [...left, machineControl] : left} right={right}
                  primary={
                    <div className="composer-actions">
                      {working && onStop && <button type="button" data-native-chat-critical-action="stop"
                        aria-label="停止当前回合" title="停止当前回合" aria-busy={stopping} disabled={offline || stopping} onClick={() => void stop()}>
                        <Square aria-hidden size={11} fill="currentColor" />
                      </button>}
                      {!(working && onStop && !hasContent && command === null && intent === null) && <button type="button" aria-label={isPrivate ? '核对私有草稿' : intent !== null ? '预览定时计划' : command === null ? '发送' : '沉淀为技能'}
                        data-skill-command={command === null ? undefined : ''} disabled={intent !== null ? scheduleBlocked : command === null ? sendDisabled : !canPackage}
                        onMouseDown={event => event.preventDefault()} onClick={event => { if (!(event.detail > 1)) void send() }}>
                        {intent !== null ? <Clock3 aria-hidden size={16} strokeWidth={1.75} /> : command === null ? <ArrowUp aria-hidden size={17} strokeWidth={2} /> : <BookOpen aria-hidden size={16} strokeWidth={1.75} />}
                      </button>}
                    </div>
                  } />
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
