// @ts-nocheck
/* Port seam for /workspace/multica/packages/views/editor + rich-content.
 *
 * The SA-44 port kept donor component trees but stubbed the editor with a bare
 * textarea and a one-line `useComposerSubmit`. That is where the drawer
 * interior drifted from Multica: comment bodies lost the readonly rich-text
 * renderer (so cards had no visible content), the composer lost the donor
 * readonly-first shell / max-h cap / submit lock, and the await-then-render
 * send contract lost single-flight, the upload gate, afterAccepted focus and
 * rejection handling.
 *
 * Sources (verbatim behavior / class recipes):
 *   packages/views/editor/readonly-content.tsx:32-50 → rich-content/rich-content.tsx:605-623, :628-655
 *   packages/views/editor/content-editor.tsx (onSubmit → submit-shortcut.ts)
 *   packages/views/editor/extensions/submit-shortcut.ts:12-25, :84-105
 *   packages/views/editor/use-composer-submit.ts:88-176
 *   packages/views/issues/components/comment-input.tsx:288-326 (editor wrapper)
 *   packages/views/issues/components/comment-input.tsx:330-352 (readonly-first shell)
 *   packages/views/editor/styles/prose.css:139-157 (p spacing / line-height)
 */
import { forwardRef, useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { uploadOrQueue } from '../../composer-upload'
export type ContentEditorRef = {
  focus: (options?: FocusOptions) => void
  blur?: () => void
  getMarkdown?: () => string
  clearContent?: () => void
  flushPendingUpdate?: () => string | null
  insertText?: (text: string) => boolean
  uploadFile?: (file: File) => void
}

/** RichContent's settled document renderer for plain text (markdown-limit.ts:
 *  `rendersAsPlainText` is true for ordinary short comments). The wrapper is
 *  `contentWrapperProps` at rich-content.tsx:610-623; the `<p>` gets prose.css's
 *  0.625rem paragraph spacing and 1.625 leading through `.rich-text-editor`. */
export function ReadonlyContent(props: any) {
  const content = props.content ?? props.value ?? ''
  return (
    <div data-rich-content="" data-mc="content" data-density="document" data-phase="settled"
      className="rich-text-editor readonly text-body">
      {typeof content === 'string' ? <p>{content}</p> : props.children ?? null}
    </div>
  )
}
export function Attachment(props: any) {
  const record = props.attachment?.attachment ?? props.attachment
  return (
    <div data-mc="attachment-image" className="overflow-hidden rounded-md border border-border bg-muted/40"
      style={{ width: 180, height: 100 }}>
      <span className="sr-only">{record?.filename ?? ''}</span>
    </div>
  )
}
export function AttachmentDownloadProvider({ children }: { children?: ReactNode }) { return <>{children}</> }
export function useFileDropZone() { return { isDragOver: false, bind: {}, dropZoneProps: {} as any } }
export function FileDropOverlay() { return null }
/** comment-input.tsx:114-119 — `useLazyEditor` mounts the editor on first intent.
 *  The port's single textarea is always ready, so `activate` is the focus path
 *  registered by comment-input.tsx:122 (composer-focus.ts). */
export function useLazyEditor(_opts?: any) {
  const activate = () => {
    const editor = _opts?.editorRef?.current
    if (typeof editor?.focus === 'function') editor.focus({ preventScroll: true })
  }
  return { active: true, ready: true, activate, onReady: () => undefined, uploadOrQueue }
}
export function useUploadGate(_ref?: any) {
  return { uploading: false, onUploadingChange: () => undefined, isBlocked: () => false, bind: {} as any }
}
/** The editor itself: donor `ContentEditor` owns a ProseMirror surface whose
 *  content grows and is scrolled by comment-input.tsx's `flex-1 min-h-0
 *  overflow-y-auto px-3 py-2` wrapper. This port uses one textarea with the
 *  donor's own growth rule (content height, no resize handle) and the donor
 *  submit-shortcut: Enter or Cmd/Ctrl+Enter sends, Shift+Enter inserts a line,
 *  composing / IME / key repeat never sends (submit-shortcut.ts:12-25). */
export const ContentEditor = forwardRef(function ContentEditor(props: any, ref) {
  const r = useRef<HTMLTextAreaElement>(null)
  const composing = useRef(false)
  const measured = useRef<string | null>(null)
  const measure = useCallback((el: HTMLTextAreaElement | null, value: string) => {
    if (!el) return
    if (measured.current === value) return
    measured.current = value
    el.style.height = 'auto'
    el.style.height = `${el.scrollHeight}px`
  }, [])
  useImperativeHandle(ref, () => ({
    focus: (options?: FocusOptions) => {
      if (typeof r.current?.focus === 'function') r.current.focus({ preventScroll: true, ...options })
    },
    blur: () => { if (typeof r.current?.blur === 'function') r.current.blur() },
    getMarkdown: () => r.current?.value ?? '',
    clearContent: () => { if (r.current) { r.current.value = ''; measure(r.current, ''); props.onUpdate?.('') } },
    flushPendingUpdate: () => null,
    insertText: (text: string) => {
      if (!r.current || props.disabled) return false
      r.current.value += text
      measure(r.current, r.current.value)
      props.onUpdate?.(r.current.value)
      return true
    },
    uploadFile: () => undefined,
  }))
  // Measure only before paint, and only when the value actually changed. The
  // previous onChange + post-paint useEffect pair measured the same draft twice.
  useLayoutEffect(() => {
    measure(r.current, r.current?.value ?? '')
  }, [props.value, measure])
  return (
    <div className="rich-text-editor text-body">
      <textarea ref={r} rows={1} aria-label={props.placeholder} placeholder={props.placeholder}
        data-mc="comment-composer-input"
        defaultValue={typeof props.value === 'string' ? props.value : ''}
        disabled={!!props.disabled}
        readOnly={!!props.readOnly}
        className="block w-full resize-none border-0 bg-transparent p-0 text-body leading-relaxed text-foreground outline-none placeholder:text-muted-foreground"
        onCompositionStart={() => { composing.current = true }}
        onCompositionEnd={() => { composing.current = false }}
        onBlur={() => { composing.current = false }}
        onChange={(e) => {
          if (props.disabled) return
          measure(e.currentTarget, e.target.value)
          props.onUpdate?.(e.target.value)
        }}
        onKeyDown={(e) => {
          if (props.disabled || e.key !== 'Enter' || e.repeat || composing.current ||
            (e.nativeEvent as any).isComposing || (e.nativeEvent as any).keyCode === 229 || e.keyCode === 229) return
          // shouldReplayNativeEnter: Shift+Enter stays native when plain Enter is Send.
          if (e.shiftKey) return
          e.preventDefault(); props.onSubmit?.()
        }}
      />
    </div>
  )
})

const defaultNormalize = (raw: string) => raw.replace(/(\n\s*)+$/, "").trim();

/** Verbatim contract of use-composer-submit.ts:88-176. submit() is async and
 *  returns void (the donor's ComposerSubmit type), `inFlight` is a synchronous
 *  single-flight ref, the upload gate is re-checked at submit time, `onAccepted`
 *  + `runAfterAccepted` run ONLY on acceptance, and a rejection keeps the draft. */
export function useComposerSubmit(opts: any = {}) {
  const [submitting, setSubmitting] = useState(false)
  const inFlight = useRef(false)
  const optsRef = useRef(opts)
  optsRef.current = opts
  const mountedRef = useRef(true)
  const focusFrameRef = useRef<number | null>(null)
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      if (focusFrameRef.current !== null) cancelAnimationFrame(focusFrameRef.current)
      focusFrameRef.current = null
    }
  }, [])
  const runAfterAccepted = useCallback(() => {
    const o = optsRef.current
    const mode = typeof o.afterAccepted === 'function' ? o.afterAccepted() : (o.afterAccepted ?? 'none')
    if (mode === 'none') return
    if (focusFrameRef.current !== null) cancelAnimationFrame(focusFrameRef.current)
    focusFrameRef.current = requestAnimationFrame(() => {
      focusFrameRef.current = null
      if (!mountedRef.current) return
      if (mode === 'blur') { optsRef.current.editorRef.current?.blur?.(); return }
      const container = optsRef.current.containerRef?.current
      const active = typeof document === 'undefined' ? null : document.activeElement
      const ownsFocus = !container || !active || active === document.body || container.contains(active)
      if (!ownsFocus) return
      optsRef.current.editorRef.current?.focus?.({ preventScroll: true })
    })
  }, [])
  const submit = useCallback(async () => {
    const o = optsRef.current
    const raw = o.editorRef.current?.getMarkdown() ?? ''
    const content = (o.normalize ?? defaultNormalize)(raw)
    if (!content || inFlight.current) return
    if (typeof o.uploadGate?.isBlocked === 'function' && o.uploadGate.isBlocked()) return
    inFlight.current = true
    setSubmitting(true)
    try {
      const accepted = await (o.onSubmit?.(content) ?? true)
      if (accepted) { o.onAccepted?.(accepted); runAfterAccepted() }
    } catch {
      // donor: caller surfaces its own error toast; the draft stays for retry.
    } finally {
      inFlight.current = false
      setSubmitting(false)
    }
  }, [runAfterAccepted])
  return { submitting, submit }
}
