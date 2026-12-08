type DraftStore = {
  getDraft: (key: string) => string | undefined
  getAnnotations: (key: string) => unknown[]
  setDraft: (key: string, value: string) => void
}
const empty: DraftStore = {
  getDraft: () => undefined,
  getAnnotations: () => [],
  setDraft: () => undefined,
}
export function useCommentDraftStore(): DraftStore
export function useCommentDraftStore<T>(sel: (s: DraftStore) => T): T
export function useCommentDraftStore<T>(sel?: (s: DraftStore) => T) {
  if (sel) return sel(empty)
  return empty
}
useCommentDraftStore.getState = () => empty
export function useCommentBodyFoldStore() { return { folded: false } }
export function useCommentCollapseStore() { return { collapsed: false } }
export function useCommentComposerStore() { return {} }
