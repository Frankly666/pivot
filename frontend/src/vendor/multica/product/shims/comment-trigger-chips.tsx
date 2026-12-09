// @ts-nocheck
/** SA-58: donor composer toolbar / thread reply chips. */
export function CommentTriggerChips({ recipients }: any) {
  if (!recipients?.length) return null
  return <span data-mc="comment-trigger-chips" className="inline-flex items-center gap-1 text-caption text-muted-foreground">
    {recipients.map((r: any) => <span key={r.id ?? r.name}>{r.name}</span>)}
  </span>
}
