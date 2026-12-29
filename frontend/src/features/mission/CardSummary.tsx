import { memo, useEffect, useRef, type MouseEvent, type ReactNode } from 'react'
import { Dialog, HoverCard } from 'radix-ui'
import { ArrowUpRight, FileText, X } from 'lucide-react'
import { Markdown } from '../../lib/markdown'
import { SuperAgentMark } from '../../ui/PivotBrandMarks'
import ExecutorAgentIcon from '../settings/ExecutorAgentIcon'
import { LOBE_MARKS } from '../../vendor/lobe-icons/index'
import { listenOutsideScrollDismiss } from '../../ui/floatingCollision'
import { HOVER_TIMING, useHoverGroup } from '../../ui/hoverIntent'
import { isPointInSafeTriangle, SAFE_MENU_TIMING, type Point2D } from '../../ui/waitingMotion'
import { CopyButton } from './CopyButton'
import { cleanMarkdownSnippet } from './summaryText'
import { useState } from 'react'

export interface CardSummaryMeta {
  readonly heading: string
  readonly statusText: string
  readonly statusTone: string
  readonly goal: string
  readonly next: string
  readonly agent: string
  readonly agentLabel: string
  readonly age: string
  readonly onOpenTask: () => void
}

export interface CardSummaryProps {
  readonly id: string
  readonly detail: string
  readonly hasDetail: boolean
  readonly meta: CardSummaryMeta
  readonly children: ReactNode
}

function stopCardClick(event: MouseEvent) {
  event.stopPropagation()
}

function ConclusionBody({ detail, next }: { readonly detail: string; readonly next: string }) {
  return (
    <div className="card-conclusion__scroll">
      <Markdown text={cleanMarkdownSnippet(detail)} className="card-conclusion__md" />
      {next && <p className="card-conclusion__next">下一步 · {next}</p>}
    </div>
  )
}

function ConclusionFooter({ meta, hint }: { readonly meta: CardSummaryMeta; readonly hint?: string }) {
  return (
    <div className="card-conclusion__foot">
      <span className="card-conclusion__origin">
        {meta.agent && (LOBE_MARKS[meta.agent]
          ? <ExecutorAgentIcon executorClass={meta.agent} size={14} className="worker-mark-20" />
          : <SuperAgentMark size={14} strokeWidth={1.85} />)}
        {meta.agentLabel && <span>{meta.agentLabel}</span>}
        {meta.age && <span className="card-conclusion__age">{meta.age}</span>}
      </span>
      {hint && <span className="card-conclusion__hint">{hint}</span>}
    </div>
  )
}

/** One-line summary on the card face; hover reveals the full conclusion on web,
 * and a compact icon opens a refined bottom sheet on mobile or touch screens. */
export const CardSummary = memo(function CardSummary({ id, detail, hasDetail, meta, children }: CardSummaryProps) {
  const [sheetOpen, setSheetOpen] = useState(false)
  const hover = useHoverGroup('board-cards', {
    delayMs: HOVER_TIMING.previewDelayMs,
    closeBufferMs: HOVER_TIMING.closeBufferMs,
  })
  const contentRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLDivElement>(null)
  const lastPointer = useRef<Point2D | null>(null)
  const safeHoldTimer = useRef<number>(0)

  useEffect(() => () => {
    window.clearTimeout(safeHoldTimer.current)
  }, [])

  useEffect(() => {
    if (!hover.open) return
    return listenOutsideScrollDismiss(contentRef.current, hover.closeNow, triggerRef.current)
  }, [hover.closeNow, hover.open])

  if (!hasDetail) {
    return <div className="card__body" id={id}>{children}</div>
  }

  // Ep 025 warm-start preview card + Ep 002 safe-triangle guard + Ep 026 scroll dismiss.
  const scheduleOpen = () => {
    window.clearTimeout(safeHoldTimer.current)
    hover.enter()
  }

  const scheduleClose = (event?: MouseEvent) => {
    window.clearTimeout(safeHoldTimer.current)
    const rect = contentRef.current?.getBoundingClientRect()
    const prev = lastPointer.current
    const curr = event ? { x: event.clientX, y: event.clientY } : null
    const inTriangle = Boolean(
      hover.open && rect && prev && curr && (
        isPointInSafeTriangle(curr, prev, rect, 'right') || isPointInSafeTriangle(curr, prev, rect, 'left')
      ),
    )
    if (inTriangle) {
      hover.cancelClose()
      safeHoldTimer.current = window.setTimeout(hover.closeNow, SAFE_MENU_TIMING.maxHoldMs)
      return
    }
    hover.leave()
  }

  return (
    <div className="card__summary-wrap">
      <HoverCard.Root open={hover.open} onOpenChange={(next) => (next ? hover.enter() : hover.closeNow())} openDelay={HOVER_TIMING.previewDelayMs} closeDelay={HOVER_TIMING.closeBufferMs}>
        <HoverCard.Trigger asChild>
          <div
            ref={triggerRef}
            className="card__body"
            id={id}
            data-has-detail="true"
            onMouseEnter={(event) => { lastPointer.current = { x: event.clientX, y: event.clientY }; scheduleOpen() }}
            onMouseMove={(event) => { lastPointer.current = { x: event.clientX, y: event.clientY } }}
            onMouseLeave={(event) => scheduleClose(event)}
          >
            {children}
          </div>
        </HoverCard.Trigger>
        <HoverCard.Portal>
          <HoverCard.Content
            ref={contentRef}
            className="card-conclusion-pop"
            data-tone={meta.statusTone}
            side="bottom"
            align="start"
            sideOffset={8}
            collisionPadding={16}
            onMouseEnter={() => { window.clearTimeout(safeHoldTimer.current); hover.cancelClose() }}
            onMouseLeave={() => scheduleClose()}
            onClick={stopCardClick}
          >
            <div className="card-conclusion__head">
              <div className="card-conclusion__title-group">
                <span className="card-conclusion__dot" aria-hidden="true" />
                <span className="card-conclusion__label">{meta.heading}</span>
                <span className="card-conclusion__badge">{meta.statusText}</span>
              </div>
              <CopyButton text={detail} className="card-conclusion__copy" label="复制详细结论" copiedLabel="已复制" />
            </div>
            <ConclusionBody detail={detail} next={meta.next} />
            <ConclusionFooter meta={meta} hint="点击卡片查看完整记录" />
          </HoverCard.Content>
        </HoverCard.Portal>
      </HoverCard.Root>

      <Dialog.Root open={sheetOpen} onOpenChange={setSheetOpen}>
        <Dialog.Trigger asChild>
          <button
            type="button"
            className="card__summary-more"
            aria-label={`查看${meta.heading}`}
            title={`查看${meta.heading}`}
            onClick={stopCardClick}
          >
            <FileText size={13} aria-hidden="true" />
          </button>
        </Dialog.Trigger>
        <Dialog.Portal>
          <Dialog.Overlay className="card-conclusion-scrim" onClick={stopCardClick} />
          <Dialog.Content
            className="card-conclusion-sheet"
            data-tone={meta.statusTone}
            onClick={stopCardClick}
            onOpenAutoFocus={event => event.preventDefault()}
          >
            <span className="card-conclusion__grabber" aria-hidden="true" />
            <div className="card-conclusion__head">
              <div className="card-conclusion__title-group">
                <span className="card-conclusion__dot" aria-hidden="true" />
                <Dialog.Title className="card-conclusion__label">{meta.heading}</Dialog.Title>
                <span className="card-conclusion__badge">{meta.statusText}</span>
              </div>
              <Dialog.Close asChild>
                <button type="button" className="card-conclusion__close" aria-label="关闭">
                  <X size={16} aria-hidden="true" />
                </button>
              </Dialog.Close>
            </div>
            <Dialog.Description className="card-conclusion__goal">{meta.goal}</Dialog.Description>
            <ConclusionBody detail={detail} next={meta.next} />
            <div className="card-conclusion__sheet-foot">
              <ConclusionFooter meta={meta} />
              <div className="card-conclusion__actions">
                <CopyButton text={detail} className="card-conclusion__copy" label="复制详细结论" copiedLabel="已复制" />
                <button
                  type="button"
                  className="card-conclusion__open"
                  onClick={() => { setSheetOpen(false); meta.onOpenTask() }}
                >
                  <span>查看任务</span>
                  <ArrowUpRight size={14} aria-hidden="true" />
                </button>
              </div>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  )
})
