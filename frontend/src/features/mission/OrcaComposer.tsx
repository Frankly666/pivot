import { previewPrompt, type PromptPreview } from './PromptBubble'
import { lazy, Suspense, useSyncExternalStore, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { getSlashOptions } from './ComposerSlashMenu'
import { getTemplateMentionOptions } from './ComposerTemplateMenu'
import type { WorkerTemplateDto } from '../../contracts/workerTemplates'
import { dailyImageAttachment, useComposerUpload } from './useComposerUpload'
import { OrcaComposerField } from './OrcaComposerField'
import type { ComposerControl } from './OrcaComposerToolbar'
import './OrcaComposerMobile.css'
// Chat-only styles stay out of the board entry and are loaded with the composer.
import '../../styles/orca-native-chat.chat.css'
import '../../styles/orca-native-chat.css'
import type { WorkerChoice } from './WorkerModel'
import { PriorityPicker, type PrioritySelection } from './PriorityPicker'
import { createChatDrafts } from './chatDrafts'
import { privateCommand, reviewDraft } from '../../lib/capabilityDraft'
import { SurfacePlaceholder } from '../../ui/SurfacePlaceholder'
import { type KernelTransport } from '../../lib/transport'
import { isRestrictedCloud } from '../../lib/cloud'
import { registerGlobalComposerFocus, restoreGlobalDispatchFocus } from './globalDispatch'
import { scheduleCommand } from '../schedules/scheduleText'
import { skillCommand } from '../../plugins/capabilities/skillCommand'
import { Plus } from 'lucide-react'
import { toChatAttachment } from '../../ui/attachmentPreview'

/* ── Composer: NativeChatComposerField + NativeChatComposerToolbar ──────────── */

const WorkerModel = lazy(async () => ({ default: (await import('./WorkerModel')).WorkerModel }))

export interface ComposerContext {
  todo?: { source: { id: string; project: string | null }; release(): void }
  priority?: PrioritySelection
  executorControl?: React.ReactNode
  templateControl?: React.ReactNode
  workerTemplates?: readonly WorkerTemplateDto[]
  onSelectTemplate?: (slug: string) => void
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
  const [slashIndex, setSlashIndex] = useState(0)
  const [slashDismissed, setSlashDismissed] = useState(false)
  const dailyCodex = !!composer?.daily && !isRestrictedCloud()
  const slashOptions = slashDismissed ? [] : getSlashOptions(draft, canPackage, canSchedule, dailyCodex)
  const templateOptions = slashDismissed || slashOptions.length > 0 || !global || composer?.daily
    ? []
    : getTemplateMentionOptions(draft, composer?.workerTemplates)
  const activeSlash = slashOptions.length ? Math.min(slashIndex, slashOptions.length - 1) : 0
  const activeTemplate = templateOptions.length ? Math.min(slashIndex, templateOptions.length - 1) : 0
  useEffect(() => { setSlashDismissed(false); setSlashIndex(0) }, [draft])
  const restoreFrame = useRef<number | null>(null)
  useEffect(() => { if (todo) textarea.current?.focus({ preventScroll: true }) }, [todo?.source.id])
  const sendDisabled = disabled || composer?.choice?.unavailable || priority?.busy || !hasContent || !filesAllowed
  const inputDisabled = !!composer?.choice?.busy || uploading
  const { dragging, setDragging, uploadingItems, dragDepth, upload, uploadFiles } = useComposerUpload({ composer, drafts, scope, disabled: Boolean(disabled), inputDisabled, imagesOnly })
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
  const selectSlash = (insert: string) => {
    drafts.update(scope, { text: insert, error: '' })
    setSlashDismissed(true)
    requestAnimationFrame(() => textarea.current?.focus({ preventScroll: true }))
  }
  const selectTemplate = (tpl: WorkerTemplateDto) => {
    composer?.onSelectTemplate?.(tpl.slug)
    drafts.update(scope, { text: '', error: '' })
    setSlashDismissed(true)
    requestAnimationFrame(() => textarea.current?.focus({ preventScroll: true }))
  }
  const left: readonly ComposerControl[] = composer ? [
    { id: 'attach', content: <button type="button" disabled={disabled || command !== null || intent !== null || isPrivate} aria-label="上传附件" title={imagesOnly ? '上传 PNG/JPEG 图片' : '上传图片或文档'}
      className="pivot-attach" onClick={() => fileRef.current?.click()}><Plus size={17} strokeWidth={1.75} /></button> },
    ...(composer.modeControl ? [{ id: 'mode', content: composer.modeControl }] : []),
    ...(priority ? [{ id: 'priority', content: <PriorityPicker automatic label="本次任务优先级" disabled={disabled} {...priority} /> }] : []),
    ...(composer.templateControl ? [{ id: 'template', content: composer.templateControl, priority: 1 }] : []),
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
  return <OrcaComposerField
    composer={composer} state={state} draft={draft} disabled={Boolean(disabled)} slashOptions={slashOptions} activeSlash={activeSlash}
    selectSlash={selectSlash} templateOptions={templateOptions} activeTemplate={activeTemplate} selectTemplate={selectTemplate}
    setSlashIndex={setSlashIndex} setSlashDismissed={setSlashDismissed} composing={composing} setNotice={setNotice}
    dragging={dragging} setDragging={setDragging} dragDepth={dragDepth} fileRef={fileRef} textarea={textarea} upload={upload} uploadFiles={uploadFiles}
    files={files} uploadingItems={uploadingItems} drafts={drafts} scope={scope} showOffline={showOffline} issue={issue} notice={notice}
    uploading={uploading} stopping={stopping} intent={intent} canSchedule={canSchedule} scheduleBlocked={scheduleBlocked} schedule={schedule}
    openSchedule={openSchedule} command={command} canPackage={canPackage} workshop={workshop} openWorkshop={openWorkshop} todo={todo}
    inputDisabled={inputDisabled} working={working} onStop={onStop} offline={offline} hasContent={hasContent} isPrivate={isPrivate}
    sendDisabled={sendDisabled} imagesOnly={imagesOnly} global={global} left={left} right={right} send={send} stop={stop} />
}
