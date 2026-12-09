// @ts-nocheck
// SA-58: donor CommentCardImpl spreads `annotation.captureProps`, calls
// `annotation.cardRef(node)` and paints `annotation.popup`. Return a real
// (inert) shape so the donor tree renders instead of crashing.
const NOOP = () => undefined
export function useCommentAnnotations(..._args: any[]) {
  return {
    captureProps: {},
    popup: null,
    cardRef: NOOP,
    activeSourceCommentId: null as string | null,
    composer: undefined,
    addSelection: NOOP,
    editAnnotation: NOOP,
  }
}
