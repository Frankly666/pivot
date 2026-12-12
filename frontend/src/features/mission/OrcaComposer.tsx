import { WorkerModel, type WorkerChoice } from './WorkerModel'
import { useSyncExternalStore, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createChatDrafts } from './chatDrafts'
import { type KernelTransport } from '../../lib/transport'
import { registerGlobalComposerFocus } from './globalDispatch'
import { ArrowUp, Ellipsis, Paperclip, Square, X } from 'lucide-react'
import { translate } from '@/i18n/orca-i18n-pivot'

/* ── Composer: NativeChatComposerField + NativeChatComposerToolbar ──────────── */

type ComposerControl = {
  readonly id: string
  readonly content: React.ReactNode
  readonly priority?: number
}

/** Orca's `NativeChatComposerToolbar` measure: data-compact, priority hide,
 * moreWidth, --composer-atomic-width, terminal overflow, ResizeObserver. */
function OrcaComposerToolbar({ left, right, primary, textarea }: {
  readonly left: readonly ComposerControl[]
  readonly right: readonly ComposerControl[]
  readonly primary: React.ReactNode
  readonly textarea: React.RefObject<HTMLTextAreaElement | null>
}) {
  const root = useRef<HTMLDivElement>(null)
  const primaryRef = useRef<HTMLDivElement>(null)
  const moreRef = useRef<HTMLDivElement>(null)
  const [layout, setLayout] = useState<{ compact: boolean; hidden: string[]; terminal: boolean }>({ compact: false, hidden: [], terminal: false })
  const [open, setOpen] = useState(false)
  const controls = [...left, ...right]
  const measureRef = useRef<() => void>(() => {})
  const measure = useCallback(() => {
    const bar = root.current
    if (!bar || bar.clientWidth === 0) return
    const nodes = Array.from(bar.querySelectorAll<HTMLElement>('[data-composer-control]'))
    bar.dataset.terminal = 'false'
    const widths = new Map<string, number>()
    const gap = (element: Element | null): number => element ? Number.parseFloat(getComputedStyle(element).columnGap) || 0 : 0
    const leftGap = gap(bar.firstElementChild)
    const rightGap = gap(bar.lastElementChild)
    const groupGap = gap(bar)
    const primaryWidth = primaryRef.current?.getBoundingClientRect().width ?? 0
    const moreWidth = moreRef.current?.getBoundingClientRect().width ?? 0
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
    for (const compact of open ? [true] : [false, true]) {
      bar.dataset.compact = String(compact)
      for (const node of nodes) widths.set(node.dataset.composerControl!, node.getBoundingClientRect().width)
      next = { compact, hidden: [], terminal: false }
      if (required(next.hidden) <= bar.clientWidth) break
      if (compact) {
        const candidates = controls.filter((item) => item.priority !== undefined && !next.hidden.includes(item.id))
          .sort((a, b) => a.priority! - b.priority!)
        for (const item of candidates) {
          if (required(next.hidden) <= bar.clientWidth) break
          next.hidden.push(item.id)
        }
        next.terminal = required(next.hidden) > bar.clientWidth
        bar.dataset.terminal = String(next.terminal)
        const atomicWidth = Math.max(primaryWidth, moreWidth,
          ...controls.filter((item) => !next.hidden.includes(item.id)).map((item) => widths.get(item.id) ?? 0))
        const host = bar.closest<HTMLElement>('[data-composer-field]')
        if (host) host.style.setProperty('--composer-atomic-width', `${atomicWidth}px`)
      }
    }
    bar.dataset.compact = String(next.compact)
    setLayout((previous) => previous.compact === next.compact &&
      previous.hidden.join() === next.hidden.join() && previous.terminal === next.terminal ? previous : next)
  }, [controls, left, right, open])
  measureRef.current = measure
  useLayoutEffect(() => { measure() }, [measure])
  useLayoutEffect(() => {
    const bar = root.current
    if (!bar) return
    const resize = new ResizeObserver(() => measureRef.current())
    const observe = () => {
      resize.disconnect()
      resize.observe(bar)
      const host = bar.closest('[data-composer-field]')
      if (host) resize.observe(host)
      for (const node of bar.querySelectorAll<HTMLElement>('[data-composer-control]')) resize.observe(node)
      if (primaryRef.current) resize.observe(primaryRef.current)
      if (moreRef.current) resize.observe(moreRef.current)
      measureRef.current()
    }
    const mutations = new MutationObserver(observe)
    mutations.observe(bar, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['aria-expanded'] })
    document.fonts?.addEventListener('loadingdone', observe)
    observe()
    return () => { resize.disconnect(); mutations.disconnect(); document.fonts?.removeEventListener('loadingdone', observe) }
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
    <div ref={root} data-compact={layout.compact} data-terminal={layout.terminal}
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
      <div className="ml-auto flex shrink-0 items-center gap-1.5 group-data-[terminal=true]/toolbar:contents">
        {right.map(renderControl)}
        <div ref={primaryRef} className="inline-flex shrink-0">{primary}</div>
      </div>
      <span className="sr-only" aria-live="polite">{textarea.current?.value ?? ''}</span>
    </div>
  )
}

export interface ComposerContext {
  drafts: ReturnType<typeof createChatDrafts>
  connected: boolean
  daily?: string
  choice?: WorkerChoice
  transport: KernelTransport
  scope: string
}

export function OrcaComposer({ onSend, working, onStop, seed, composer }: {
  readonly composer?: ComposerContext
  readonly onSend: (text: string, handles?: readonly string[]) => Promise<unknown>
  readonly working: boolean
  readonly onStop?: () => void
  readonly seed?: string | null
}) {
  const textarea = useRef<HTMLTextAreaElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const [local] = useState(createChatDrafts)
  const drafts = composer?.drafts ?? local
  const scope = composer?.scope ?? 'global'
  const { text: draft, files, uploading, error } = useSyncExternalStore(
    drafts.subscribe, () => drafts.read(scope), () => drafts.read(scope),
  )
  const offline = composer?.connected === false
  const showOffline = offline && !composer?.daily
  const disabled = composer?.choice?.busy || uploading || offline
  const global = composer?.scope === 'global'
  useEffect(() => {
    if (global) return registerGlobalComposerFocus('global', () => textarea.current?.focus())
  }, [global])
  useEffect(() => { if (seed) { drafts.update(scope, { text: seed }); textarea.current?.focus() } }, [seed, drafts, scope])
  useLayoutEffect(() => {
    const input = textarea.current
    if (!input) return
    input.style.height = 'auto'
    input.style.height = input.scrollHeight + 'px'
  }, [draft])
  async function upload(file: File) {
    if (!composer || disabled) return
    drafts.update(scope, { uploading: true, error: '' })
    try {
      const result = await composer.transport.uploadAttachment(file, file.name, undefined, composer.daily)
      drafts.update(scope, { files: [...drafts.read(scope).files, result] })
    } catch (cause) {
      drafts.update(scope, { error: cause instanceof Error ? cause.message : '附件上传失败' })
    } finally { drafts.update(scope, { uploading: false }) }
  }
  const send = () => {
    if (!disabled) return drafts.send(scope, onSend)
  }
  const stop = async () => {
    try { await onStop?.() }
    catch { drafts.update(scope, { error: '停止失败，请重试' }) }
  }
  const left: readonly ComposerControl[] = composer ? [
    { id: 'attach', content: <button type="button" disabled={disabled} aria-label="上传附件" title="上传图片或文档"
      className="pivot-attach" onClick={() => fileRef.current?.click()}><Paperclip size={16} /></button> },
  ] : []
  const right: readonly ComposerControl[] = composer?.choice ? [
    { id: 'model', content: <WorkerModel choice={composer.choice} /> },
  ] : []
  return (
    <div data-composer-field="" className="@container/composer-field shrink-0 bg-chat-pane">
      <div className="native-chat-composer-gutter pt-2 pb-4">
        <div className="relative w-full mx-auto max-w-(--chat-content-max-width)">
          <div data-native-chat-dock-pinned=""
            className="group/composer border p-1.5 shadow-xs rounded-xl native-chat-composer-card border-chat-composer-border bg-chat-composer-surface [contain:paint]">
            <input hidden type="file" ref={fileRef} accept=".png,.jpg,.jpeg,.txt,.md" onChange={(event) => {
              const file = event.target.files?.[0]
              if (file) void upload(file)
              event.target.value = ''
            }} />
            {files.map((file) => <button key={file.handle} type="button" className="pivot-attachment"
              onClick={() => drafts.update(scope, { files: files.filter((f) => f.handle !== file.handle) })} aria-label={'移除 ' + file.title}>
              {file.title}<X size={12} /></button>)}
            {(showOffline || error || uploading) && <div className="pivot-warning" role="status">
              {showOffline ? '连接中断，恢复后可发送' : uploading ? '正在上传…' : error}</div>}
            <div className="group/suggestion relative">
              <textarea ref={textarea} rows={1} value={draft} data-native-chat-composer-input=""
                onChange={(event) => drafts.update(scope, { text: event.target.value, error: '' })}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing && event.keyCode !== 229) {
                    event.preventDefault(); void send()
                  }
                }}
                aria-label={composer?.daily ? '输入问题' : global ? '发起对话' : '追问任务'} placeholder={composer?.daily ? '输入问题，或添加一份资料…' : global ? '描述目标，或附上资料…' : '补充要求或追问结果…'}
                className="w-full bg-transparent px-2 py-1 text-sm outline-none min-h-12 max-h-[calc(8lh+0.5rem)] text-chat-foreground-strong placeholder:text-chat-foreground-faint overflow-y-auto scrollbar-sleek resize-none" />
            </div>
            <div className="flex flex-wrap items-center gap-2 pt-0.5">
              <OrcaComposerToolbar left={left} right={right} textarea={textarea}
                primary={
                  <div className="composer-actions">
                    {working && onStop && <button type="button" data-native-chat-critical-action="stop"
                      aria-label="停止当前回合" title="停止当前回合" disabled={offline} onClick={() => void stop()}>
                      <Square aria-hidden size={12} fill="currentColor" />
                    </button>}
                    <button type="button" aria-label="发送" disabled={disabled || !draft.trim()}
                      onMouseDown={event => event.preventDefault()} onClick={() => void send()}>
                      <ArrowUp aria-hidden size={16} />
                    </button>
                  </div>
                } />
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
