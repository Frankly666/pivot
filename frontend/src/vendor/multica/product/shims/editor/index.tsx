// @ts-nocheck
import { forwardRef, useImperativeHandle, useRef, type ReactNode } from 'react'
export type ContentEditorRef = { focus: () => void; getMarkdown?: () => string }
export const ContentEditor = forwardRef(function ContentEditor(props: any, ref) {
  const r = useRef<HTMLTextAreaElement>(null)
  useImperativeHandle(ref, () => ({ focus: () => r.current?.focus(), getMarkdown: () => r.current?.value ?? '' }))
  return (
    <div className="rich-text-editor text-body">
      <textarea ref={r} rows={1} aria-label={props.placeholder} placeholder={props.placeholder}
        defaultValue={typeof props.value === 'string' ? props.value : ''}
        className="block w-full resize-none border-0 bg-transparent p-0 text-body leading-relaxed text-foreground outline-none placeholder:text-muted-foreground"
        onChange={(e) => props.onUpdate?.(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !(e.nativeEvent as any).isComposing) { e.preventDefault(); props.onSubmit?.() } }}
      />
    </div>
  )
})
export function ReadonlyContent(props: any) { return <div className="rich-text-editor text-body" data-mc="readonly-content">{props.children ?? props.value}</div> }
export function Attachment(_props: any) { return <div data-mc="attachment-image" className="overflow-hidden rounded-md border border-border bg-muted/40" style={{ width: 180, height: 100 }} /> }
export function AttachmentDownloadProvider({ children }: { children?: ReactNode }) { return <>{children}</> }
export function useFileDropZone() { return { isDragOver: false, bind: {} as any } }
export function FileDropOverlay() { return null }
export function useLazyEditor(_opts?: any) { return { ready: true, activate: () => undefined, onReady: () => undefined, uploadOrQueue: (_f: File[]) => undefined } }
export function useUploadGate(_ref?: any) { return { uploading: false, onUploadingChange: () => undefined } }
export function useComposerSubmit() { return { submitting: false, submit: async () => true } }
