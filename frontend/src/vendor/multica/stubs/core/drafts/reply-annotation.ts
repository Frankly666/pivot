/** SA-58 stub of `@multica/core/drafts/reply-annotation`.
 *
 *  Upstream: /workspace/multica/packages/core/drafts/reply-annotation.ts
 *    hasReplyIntent(content, annotations) → !!content.trim() || annotations.some((a) => !!a.note.trim())
 *    composeAnnotatedReply(content, annotations) → content.trim() when no annotation carries a note
 *
 *  Before this fix the stub returned `false` unconditionally, so CommentInput's
 *  `normalize` produced "" for every plain-text draft and `useComposerSubmit`
 *  bailed before calling `onSubmit` (the drawer's 发送 did nothing).
 *
 *  Only the two functions CommentInput imports are ported, with the smallest
 *  local annotation shape — no Multica monorepo dependency. Annotation UI is
 *  not ported in this vendor tree (ReplyAnnotations / annotationsWithPending are
 *  shims), so in practice `annotations` is always empty here; the note branch is
 *  kept so the semantics still match upstream if annotations ever arrive. */
export interface ReplyAnnotationStub {
  note: string;
}

export function hasReplyIntent(content: string, annotations: readonly ReplyAnnotationStub[] = []): boolean {
  return !!content.trim() || annotations.some((a) => !!a.note.trim());
}

export function composeAnnotatedReply(content: string, _annotations: readonly ReplyAnnotationStub[] = []): string {
  // Upstream: `const saved = annotations.filter((a) => a.note.trim()); if (!saved.length) return body;`
  // then a quote+note composition that needs ReplyAnnotations' quote/offset fields.
  // That branch is unreachable in this vendor tree (no annotation UI is ported),
  // so only the plain-text return is kept.
  return content.trim();
}
