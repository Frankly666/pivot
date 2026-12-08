// @ts-nocheck
import { forwardRef, useImperativeHandle, useRef, useState, type ReactNode } from 'react'
export type ContentEditorRef = {
  focus: () => void
  getMarkdown?: () => string
  clearContent?: () => void
  flushPendingUpdate?: () => string | null
  insertText?: (text: string) => boolean
  uploadFile?: (file: File) => void
}
/** Minimal contenteditable-free editor: the SA-44 composer is a single textarea,
 *  with donor CommentInput driving its toolbar / submit lifecycle. */
export const ContentEditor = forwardRef(function ContentEditor(props: any, ref) {
  const r = useRef<HTMLTextAreaElement>(null)
  useImperativeHandle(ref, () => ({
    focus: () => r.current?.focus(),
    getMarkdown: () => r.current?.value ?? '',
    clearContent: () => { if (r.current) { r.current.value = ''; props.onUpdate?.('') } },
    flushPendingUpdate: () => null,
    insertText: (text: string) => { if (!r.current) return false; r.current.value += text; props.onUpdate?.(r.current.value); return true },
    uploadFile: () => undefined,
  }))
  return (
    <div className="rich-text-editor text-body">
      <textarea ref={r} rows={1} aria-label={props.placeholder} placeholder={props.placeholder}
        data-mc="comment-composer-input"
        defaultValue={typeof props.value === 'string' ? props.value : ''}
        className="block w-full resize-none border-0 bg-transparent p-0 text-body leading-relaxed text-foreground outline-none placeholder:text-muted-foreground"
        onChange={(e) => props.onUpdate?.(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !(e.nativeEvent as any).isComposing) { e.preventDefault(); props.onSubmit?.() } }}
      />
    </div>
  )
})
/** Donor ReadonlyContent paints the comment body inside CollapsibleCommentBody. */
export function ReadonlyContent(props: any) {
  return <div className="rich-text-editor text-body" data-mc="comment-content-editor">{props.content ?? props.children ?? props.value ?? null}</div>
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
export function useLazyEditor(_opts?: any) {
  return { active: true, ready: true, activate: () => undefined, onReady: () => undefined, uploadOrQueue: (_f: File[]) => undefined }
}
export function useUploadGate(_ref?: any) {
  return { uploading: false, onUploadingChange: () => undefined, bind: {} as any }
}
/** Donor composer submit lifecycle, backing both CommentInput and ReplyInput. */
export function useComposerSubmit(opts: any = {}) {
  const [submitting, setSubmitting] = useState(false)
  const submit = async () => {
    if (submitting) return false
    const editor = opts.editorRef
    const raw = editor?.current?.getMarkdown?.() ?? ''
    const content = typeof opts.normalize === 'function' ? opts.normalize(raw) : raw
    if (!content || !content.trim()) return false
    setSubmitting(true)
    try {
      const accepted = await (opts.onSubmit?.(content) ?? true)
      if (accepted !== false) { opts.onAccepted?.(); return true }
      return false
    } finally { setSubmitting(false) }
  }
  return { submitting, submit }
}
