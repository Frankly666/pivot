/** SA-58: real in-memory draft/fold stores backing donor CommentInput and
 *  CommentCard hooks (useCommentDraftStore.getState(), collapse state, etc.). */
type DraftStore = {
  getDraft: (key: string) => string | undefined
  getAnnotations: (key: string) => any[]
  setDraft: (key: string, value: string) => void
  clearDraft: (key: string) => void
  getUploads: (key: string) => any[]
  drafts: Record<string, any>
}
const drafts: Record<string, any> = {}
const annotations: Record<string, any[]> = {}
const empty: DraftStore = {
  getDraft: (key) => drafts[key],
  getAnnotations: (key) => annotations[key] ?? [],
  setDraft: (key, value) => { if (value) drafts[key] = value; else delete drafts[key] },
  clearDraft: (key) => { delete drafts[key]; delete annotations[key] },
  getUploads: () => [],
  drafts,
}
export function useCommentDraftStore(): DraftStore
export function useCommentDraftStore<T>(sel: (s: DraftStore) => T): T
export function useCommentDraftStore<T>(sel?: (s: DraftStore) => T) {
  if (sel) return sel(empty)
  return empty
}
useCommentDraftStore.getState = () => empty
const expandedIds = new Set<string>()
const manuallyCollapsedIds = new Set<string>()
const collapsed = new Map<string, boolean>()
export function useCommentBodyFoldStore<T>(sel?: (s: any) => T) {
  const store = { expandedIds, manuallyCollapsedIds, expand: (id: string) => expandedIds.add(id), collapse: (id: string) => { expandedIds.delete(id); manuallyCollapsedIds.add(id) } }
  return sel ? sel(store) : store
}
export function useCommentCollapseStore<T>(sel?: (s: any) => T) {
  const store = {
    isCollapsed: (issueId: string, id: string) => collapsed.get(`${issueId}:${id}`) ?? false,
    toggle: (issueId: string, id: string) => { const k = `${issueId}:${id}`; collapsed.set(k, !collapsed.get(k)) },
  }
  return sel ? sel(store) : store
}
export function useCommentComposerStore<T>(sel?: (s: any) => T) {
  const store = { autoFoldLongComments: false }
  return sel ? sel(store) : store
}
