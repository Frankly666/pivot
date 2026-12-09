/** SA-58: donor comment-card.tsx AttachmentList selects standalone attachments
 *  and groups them into images/files; return the real records so the donor's
 *  `data-comment-image-list` / file grid DOM renders. */
export function groupImageSequence<T>(items: T[]): T[] { return items }
export function selectStandaloneAttachments(_content: string | undefined, attachments: readonly any[] | undefined) {
  return [...(attachments ?? [])]
}
export function orderStandaloneAttachments(attachments: readonly any[] | undefined) { return [...(attachments ?? [])] }
export function standaloneAttachmentGroup(attachment: any): 'image' | 'file' {
  const type = attachment?.content_type ?? ''
  const name = attachment?.filename ?? ''
  return type.startsWith('image/') || /\.(png|jpe?g|gif|webp|svg)$/i.test(name) ? 'image' : 'file'
}
