/** SA-58: real in-memory draft/fold stores backing donor CommentInput and
 *  CommentCard hooks (useCommentDraftStore.getState(), collapse state, etc.). */
import { useSyncExternalStore } from 'react'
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
const instantExpandedIds = new Set<string>()
const manuallyCollapsedIds = new Set<string>()
const collapsed = new Map<string, boolean>()
/* Port of packages/core/issues/stores/comment-body-fold-store.ts:20-93 on the
 * same useSyncExternalStore substrate as useCommentCollapseStore below. Without
 * a changing snapshot, the 显示全部 click never re-rendered the body (the old
 * stub just returned a plain object, so React never saw the new Set). */
let foldVersion = 0
const foldListeners = new Set<() => void>()
function subscribeFold(listener: () => void) {
  foldListeners.add(listener)
  return () => { foldListeners.delete(listener) }
}
const getFoldVersion = () => foldVersion
const notifyFold = () => { foldVersion += 1; for (const listener of [...foldListeners]) listener() }
const foldStore = {
  expandedIds, instantExpandedIds, manuallyCollapsedIds,
  activeReaderCommentId: null as string | null,
  expand: (id: string, options?: { instant?: boolean }) => {
    expandedIds.add(id)
    if (options?.instant) instantExpandedIds.add(id)
    else instantExpandedIds.delete(id)
    manuallyCollapsedIds.delete(id)
    notifyFold()
  },
  collapse: (id: string) => {
    expandedIds.delete(id); instantExpandedIds.delete(id); manuallyCollapsedIds.add(id)
    notifyFold()
  },
  setActiveReader: (id: string | null) => { foldStore.activeReaderCommentId = id; notifyFold() },
  reset: () => {
    expandedIds.clear(); instantExpandedIds.clear(); manuallyCollapsedIds.clear()
    foldStore.activeReaderCommentId = null; notifyFold()
  },
}
export function useCommentBodyFoldStore<T>(sel?: (s: any) => T) {
  useSyncExternalStore(subscribeFold, getFoldVersion, getFoldVersion)
  return sel ? sel(foldStore) : foldStore
}
useCommentBodyFoldStore.getState = () => foldStore
/* Step3 dialog rework · useCommentCollapseStore now notifies React.
 *
 * Donor: packages/core/issues/stores/comment-collapse-store.ts is a zustand
 * `create()` store, so `toggle` re-renders every subscriber. Pivot has no
 * zustand (and this cut adds no dependency), so the same contract is met with
 * React's own useSyncExternalStore: a module-level Map, a listener set, and a
 * version counter as the snapshot.
 *
 * The snapshot MUST change on toggle: useSyncExternalStore compares the new
 * snapshot with the old one (Object.is) and bails out when they are equal, so
 * a stable store object would never re-render. The counter changes, React
 * re-renders, and the selector re-runs against the live Map.
 *
 * Call signature is UNCHANGED — comment-card.tsx:1394-1395 still does
 *   useCommentCollapseStore((s) => s.isCollapsed(issueId, entry.id))
 *   useCommentCollapseStore((s) => s.toggle)
 * and `toggle` keeps a stable identity, so the comment-card
 * useCallback([toggleCollapse, …]) does not re-create on each render. */
let collapseVersion = 0
const collapseListeners = new Set<() => void>()
function subscribeCollapse(listener: () => void) {
  collapseListeners.add(listener)
  return () => { collapseListeners.delete(listener) }
}
const getCollapseVersion = () => collapseVersion
const collapseStore = {
  isCollapsed: (issueId: string, id: string) => collapsed.get(`${issueId}:${id}`) ?? false,
  toggle: (issueId: string, id: string) => {
    const k = `${issueId}:${id}`
    collapsed.set(k, !collapsed.get(k))
    collapseVersion += 1
    for (const listener of [...collapseListeners]) listener()
  },
}
export function useCommentCollapseStore<T>(sel?: (s: any) => T) {
  // Subscribe for re-renders only; the selector reads the live Map on render.
  useSyncExternalStore(subscribeCollapse, getCollapseVersion, getCollapseVersion)
  return sel ? sel(collapseStore) : collapseStore
}
/* F5 (ui-feedback-rework-1fb59bd): port of
 * packages/core/issues/stores/comment-composer-store.ts:26-60's persisted
 * `autoFoldLongComments` preference (default false, global localStorage key
 * `multica_comment_composer`, JSON `state.autoFoldLongComments`). The old stub
 * returned a fresh `{ autoFoldLongComments: false }` on every render and had
 * no setter, so donor `CollapsibleCommentBody` could never collapse and the
 * donor settings row had no store to drive. Same useSyncExternalStore substrate
 * as the fold/collapse stores above (no zustand dependency in this port). */
const COMPOSER_STORE_KEY = 'multica_comment_composer'
let composerAutoFold = false
try {
  const persisted = typeof localStorage !== 'undefined' ? localStorage.getItem(COMPOSER_STORE_KEY) : null
  composerAutoFold = persisted ? JSON.parse(persisted)?.state?.autoFoldLongComments === true : false
} catch { /* unreadable storage: donor's default (false) */ }
let composerVersion = 0
const composerListeners = new Set<() => void>()
function subscribeComposer(listener: () => void) {
  composerListeners.add(listener)
  return () => { composerListeners.delete(listener) }
}
const getComposerVersion = () => composerVersion
const composerStore = {
  sticky: true,
  runningAgentReply: 'steer',
  imageLayout: 'thumbnails',
  get autoFoldLongComments() { return composerAutoFold },
  toggleSticky: () => undefined,
  setRunningAgentReply: () => undefined,
  setImageLayout: () => undefined,
  setAutoFoldLongComments: (value: boolean) => {
    composerAutoFold = value
    try {
      if (typeof localStorage !== 'undefined') localStorage.setItem(COMPOSER_STORE_KEY, JSON.stringify({ state: { autoFoldLongComments: value }, version: 0 }))
    } catch { /* storage unavailable: keep the in-memory value */ }
    composerVersion += 1
    for (const listener of [...composerListeners]) listener()
  },
}
export function useCommentComposerStore<T>(sel?: (s: any) => T) {
  useSyncExternalStore(subscribeComposer, getComposerVersion, getComposerVersion)
  return sel ? sel(composerStore) : composerStore
}
useCommentComposerStore.getState = () => composerStore
useCommentComposerStore.setState = (patch: Record<string, unknown>) => {
  if (typeof patch.autoFoldLongComments === 'boolean') composerStore.setAutoFoldLongComments(patch.autoFoldLongComments)
}
