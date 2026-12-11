// @ts-nocheck
/* Port of /workspace/multica/packages/views/issues/components/collapsible-comment-body.tsx.
 * SA-44 had this as a pass-through fragment, so the drawer interior had no
 * long-comment expand/collapse: no max-height clamp, no 200ms expand easing,
 * no 显示全部 control and no scroll-parent anchoring.
 * Verbatim seams: :37-76 useCommentExpandStyle, :97-111 anchorCommentTopOnCollapse,
 * :146-188 state/thresholds, :205-262 render recipe.
 * Thresholds: utils/comment-body-metrics.ts:12-18; `autoFoldLongComments` is
 * the donor preference read from useCommentComposerStore. */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode, type TransitionEvent } from 'react'
import { cn } from '../../components/cn'
import { BookOpen, ChevronDown } from '../../stubs/ui/icons'
import { prefersReducedMotion } from '../../stubs/core/appearance'
import { useT, useLocale } from './i18n'
import { useCommentBodyFoldStore, useCommentComposerStore } from '../../stubs/core/issues/stores'

const COMMENT_READER_TRIGGER_PX = 640
const COMMENT_READER_TRIGGER_MOBILE_PX = 560
const COMMENT_FOLD_TRIGGER_PX = 1200
const COMMENT_FOLD_HEIGHT_PX = 600
const COMMENT_FOLD_TRIGGER_MOBILE_PX = 880
const COMMENT_FOLD_HEIGHT_MOBILE_PX = 480
const MIN_DISPLAY_COUNT = 200

/** Smooth max-height expand matching DynamicBlock (donor :37-76). */
function useCommentExpandStyle(collapsed: boolean, instant: boolean, clampPx: number, innerRef: React.RefObject<HTMLDivElement | null>) {
  const prevCollapsed = useRef(collapsed)
  const [targetHeight, setTargetHeight] = useState<number | null>(null)
  /* F5′: cache the inner content's full height while it is clamped. The donor
   * measures `innerRef.current.scrollHeight` inside this layout effect, but in
   * this port that read forces a style recalculation AFTER React has already
   * removed the collapsed `max-height` on the expand commit: the browser's
   * "before-change style" becomes `none`, so changing it to the target px is
   * not interpolable and no CSSTransition is created (0 animation frames).
   * Measuring in a separate effect that only reads while collapsed keeps the
   * 600px value as the last computed style when the expand commit lands, and
   * the donor's 200ms `transition-[max-height]` then actually runs. */
  const measuredHeight = useRef<number | null>(null)
  useLayoutEffect(() => {
    if (collapsed && innerRef.current) measuredHeight.current = innerRef.current.scrollHeight
  }, [collapsed, innerRef])
  useLayoutEffect(() => {
    const wasCollapsed = prevCollapsed.current
    prevCollapsed.current = collapsed
    if (wasCollapsed && !collapsed && !instant && !prefersReducedMotion()) {
      const fullHeight = measuredHeight.current
      if (fullHeight && fullHeight > clampPx) { setTargetHeight(fullHeight); return }
    }
    setTargetHeight(null)
  }, [collapsed, instant, clampPx, innerRef])
  const onTransitionEnd = (event: TransitionEvent<HTMLDivElement>) => {
    if (event.target === event.currentTarget && event.propertyName === 'max-height') setTargetHeight(null)
  }
  if (collapsed) return { style: { maxHeight: clampPx }, animating: false, onTransitionEnd }
  if (targetHeight !== null) return { style: { maxHeight: targetHeight }, animating: true, onTransitionEnd }
  return { style: undefined, animating: false, onTransitionEnd }
}

function findScrollParent(el: HTMLElement | null): HTMLElement | null {
  let node = el?.parentElement ?? null
  while (node) {
    const style = window.getComputedStyle(node)
    if ((style.overflowY === 'auto' || style.overflowY === 'scroll') && node.scrollHeight > node.clientHeight) return node
    node = node.parentElement
  }
  return null
}

export function anchorCommentTopOnCollapse(commentId: string, originEl: HTMLElement | null): void {
  if (typeof window === 'undefined') return
  const commentEl = originEl?.closest<HTMLElement>(`[id="comment-${commentId}"]`) ?? document.getElementById(`comment-${commentId}`)
  if (!commentEl) return
  const scroller = findScrollParent(commentEl)
  if (!scroller) return
  const scrollerRect = scroller.getBoundingClientRect()
  const commentRect = commentEl.getBoundingClientRect()
  if (commentRect.top < scrollerRect.top) {
    scroller.scrollTop = Math.max(0, scroller.scrollTop + commentRect.top - scrollerRect.top - 16)
  }
}

function looksLikeLongComment(markdown: string): boolean {
  const trimmed = markdown.trim()
  if (!trimmed) return false
  if (trimmed.length > 2400) return true
  let newlines = 0
  for (let i = 0; i < trimmed.length; i++) {
    if (trimmed.charCodeAt(i) === 10) { newlines++; if (newlines > 42) return true }
  }
  return false
}
function estimateCommentMetrics(markdown: string) {
  const stripped = markdown.replace(/<!--[\s\S]*?-->/g, ' ').replace(/^```[^\n]*$/gm, ' ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ').replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/https?:\/\/\S+/g, ' ').replace(/[#>*_`~|]/g, ' ')
  const cjk = stripped.match(/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/gu)
  const cjkCount = cjk?.length ?? 0
  const wordCount = (cjkCount > 0 ? stripped.replace(/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/gu, ' ') : stripped)
    .match(/[A-Za-z0-9]+(?:['’_-][A-Za-z0-9]+)*/g)?.length ?? 0
  const count = cjkCount + wordCount
  return { count, roundedCount: count >= MIN_DISPLAY_COUNT ? Math.max(MIN_DISPLAY_COUNT, Math.round(count / 100) * 100) : 0, isCjkDominant: cjkCount >= wordCount }
}

export function CollapsibleCommentBody({ commentId, content = '', highlighted = false, hasDraftAnnotations = false, exemptFromAutoFold = false, onOpenReader, onOverflowChange, onReaderEligibleChange, className, children }: {
  commentId: string; content?: string; highlighted?: boolean; hasDraftAnnotations?: boolean; exemptFromAutoFold?: boolean
  onOpenReader?: () => void; onOverflowChange?: (v: boolean) => void; onReaderEligibleChange?: (v: boolean) => void
  className?: string; children?: ReactNode
}) {
  const { t } = useT('issues')
  const locale = useLocale()
  const isMobile = typeof window !== 'undefined' && window.matchMedia('(width < 48rem)').matches
  const triggerPx = isMobile ? COMMENT_FOLD_TRIGGER_MOBILE_PX : COMMENT_FOLD_TRIGGER_PX
  const clampPx = isMobile ? COMMENT_FOLD_HEIGHT_MOBILE_PX : COMMENT_FOLD_HEIGHT_PX
  const readerTriggerPx = isMobile ? COMMENT_READER_TRIGGER_MOBILE_PX : COMMENT_READER_TRIGGER_PX
  const autoFoldEnabled = useCommentComposerStore((s: any) => s.autoFoldLongComments)
  const isExpandedInStore = useCommentBodyFoldStore((s: any) => s.expandedIds.has(commentId))
  const isInstantExpand = useCommentBodyFoldStore((s: any) => s.instantExpandedIds.has(commentId))
  const isManuallyCollapsed = useCommentBodyFoldStore((s: any) => s.manuallyCollapsedIds.has(commentId))
  const expand = useCommentBodyFoldStore((s: any) => s.expand)
  const innerRef = useRef<HTMLDivElement>(null)
  const preClamp = useMemo(() => looksLikeLongComment(content), [content])
  const [measuredOverflowing, setMeasuredOverflowing] = useState<boolean | null>(null)
  const [measuredReaderEligible, setMeasuredReaderEligible] = useState<boolean | null>(null)
  useLayoutEffect(() => {
    const el = innerRef.current
    if (!el) return
    const measure = () => {
      const height = el.scrollHeight
      if (height === 0) return
      setMeasuredOverflowing(height > triggerPx)
      setMeasuredReaderEligible(height > readerTriggerPx)
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => observer.disconnect()
  }, [triggerPx, readerTriggerPx, content])
  const overflowing = measuredOverflowing ?? (autoFoldEnabled ? preClamp : false)
  const readerEligible = measuredReaderEligible ?? preClamp
  useEffect(() => { onOverflowChange?.(overflowing) }, [overflowing, onOverflowChange])
  useEffect(() => { onReaderEligibleChange?.(readerEligible) }, [readerEligible, onReaderEligibleChange])
  const exempt = (hasDraftAnnotations || exemptFromAutoFold) && !isManuallyCollapsed
  const expanded = isExpandedInStore || exempt
  const collapsed = autoFoldEnabled && overflowing && !expanded
  const expandMotion = useCommentExpandStyle(collapsed, isInstantExpand, clampPx, innerRef)
  const metrics = useMemo(() => (overflowing ? estimateCommentMetrics(content) : null), [overflowing, content])
  const formattedCount = useMemo(() => {
    if (!metrics || metrics.roundedCount === 0) return null
    const formatted = new Intl.NumberFormat(locale).format(metrics.roundedCount)
    return metrics.isCjkDominant
      ? t(($: any) => $.comment.fold.approx_chars, { value: formatted })
      : t(($: any) => $.comment.fold.approx_words, { value: formatted })
  }, [metrics, locale, t])
  const handleExpand = useCallback(() => { expand(commentId) }, [expand, commentId])
  return (
    <div className={cn('relative', className)}>
      <div data-comment-body-collapsed={collapsed ? commentId : undefined}
        className={cn('relative transition-[max-height] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none',
          (collapsed || expandMotion.animating) && 'overflow-hidden')}
        style={expandMotion.style} onTransitionEnd={expandMotion.onTransitionEnd}>
        <div ref={innerRef}>{children}</div>
        {collapsed ? <>
          <div aria-hidden className={cn('pointer-events-none absolute inset-x-0 bottom-0 h-28 bg-gradient-to-b from-transparent',
            highlighted ? 'via-[color-mix(in_srgb,var(--card)_95%,var(--brand)_5%)]/80 to-[color-mix(in_srgb,var(--card)_95%,var(--brand)_5%)]' : 'via-card/80 to-card')} />
          <div data-find-ignore className="absolute bottom-2 left-1/2 z-[2] inline-flex max-w-[calc(100%-1rem)] -translate-x-1/2 items-center overflow-hidden rounded-lg border border-surface-border bg-surface shadow-[var(--surface-shadow)]">
            <button type="button" onClick={handleExpand}
              className="inline-flex h-[30px] cursor-pointer items-center gap-1.5 px-2.5 text-caption font-medium whitespace-nowrap text-foreground transition-colors hover:bg-surface-hover focus-visible:outline-2 focus-visible:outline-solid focus-visible:-outline-offset-2 focus-visible:outline-ring">
              <ChevronDown className="size-3.5 shrink-0" aria-hidden />
              <span>{t(($: any) => $.comment.fold.show_all)}</span>
              {formattedCount ? <span className="font-normal text-muted-foreground">· {formattedCount}</span> : null}
            </button>
            {onOpenReader && (
              <>
                <span className="h-4 w-px shrink-0 bg-border" aria-hidden />
                <button
                  type="button"
                  onClick={onOpenReader}
                  className="inline-flex h-[30px] cursor-pointer items-center gap-1.5 px-2.5 text-caption font-medium whitespace-nowrap text-muted-foreground transition-colors hover:bg-surface-hover hover:text-foreground focus-visible:outline-2 focus-visible:outline-solid focus-visible:-outline-offset-2 focus-visible:outline-ring"
                >
                  <BookOpen className="size-3.5 shrink-0" aria-hidden />
                  <span>{t(($: any) => $.comment.reader.open_button)}</span>
                </button>
              </>
            )}
          </div>
        </> : null}
      </div>
    </div>
  )
}
