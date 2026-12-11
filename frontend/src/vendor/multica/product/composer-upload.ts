/** W-A04 upload seam: the donor's `lazy.uploadOrQueue([file])` path
 *  (packages/views/issues/components/comment-input.tsx:375 →
 *  packages/views/editor/use-lazy-editor.ts) hands the selected File to the
 *  editor; Pivot has no editor upload store, so the host's kernel attachment
 *  handler is the sole upload path (KernelTransport.uploadAttachment,
 *  lib/transport.ts:119-121). Registered by MulticaCommentComposer's
 *  onAttach prop; no DOM, no invented styles. */
let handler: ((files: readonly File[]) => void) | null = null

export function setComposerUploadHandler(next: ((files: readonly File[]) => void) | null) {
  handler = next
}

export function uploadOrQueue(files: readonly File[]) {
  handler?.(files)
}
