// @ts-nocheck
/** SA-58: donor CommentReaderModal affordance — closed by default, but the
 *  donor's BookOpen action opens it; paint the reader chrome with donor copy. */
export function CommentReaderModal({ open, entry, onClose }: any) {
  if (!open || !entry) return null
  return <div data-mc="comment-reader" role="dialog" aria-label="阅读评论" className="fixed inset-0 z-50 flex items-center justify-center bg-background/80 p-6">
    <div className="max-w-2xl rounded-card border border-surface-border bg-surface p-6 shadow-[var(--surface-shadow)]">
      <div data-comment-content={entry.id} className="rich-text-editor text-body">{entry.content ?? ''}</div>
      <button type="button" onClick={onClose} className="mt-4 text-caption text-muted-foreground">关闭</button>
    </div>
  </div>
}
