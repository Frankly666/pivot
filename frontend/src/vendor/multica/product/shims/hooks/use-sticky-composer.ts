// @ts-nocheck
/* Port of /workspace/multica/packages/views/issues/hooks/use-sticky-composer.ts:25-29.
 * `sticky` is the donor's personal preference (default true) and is false
 * below `md`; the port's desktop-only shell has no mobile breakpoint, so the
 * preference alone drives it. CommentInput.tsx:296 uses it for the donor's
 * `max-h-[40vh]` cap on a long draft — without it a 2354-char draft grows the
 * composer to 3.6k px and pushes the toolbar off-screen (F4/F5). */
import { useCommentComposerStore } from '../../../stubs/core/issues/stores'

export function useStickyComposer(..._args: any[]) {
  return useCommentComposerStore((s: any) => s.sticky) && !(typeof window !== 'undefined' && window.matchMedia('(width < 48rem)').matches)
}
