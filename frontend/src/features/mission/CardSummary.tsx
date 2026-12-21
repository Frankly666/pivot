import { useState, type MouseEvent, type ReactNode } from 'react'
import { Dialog, HoverCard } from 'radix-ui'
import { ArrowUpRight, FileText, X } from 'lucide-react'
import { Markdown } from '../../lib/markdown'
import ExecutorAgentIcon from '../settings/ExecutorAgentIcon'
import { CopyButton } from './CopyButton'
import { cleanMarkdownSnippet } from './summaryText'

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
        {meta.agent && <ExecutorAgentIcon executorClass={meta.agent} size={14} />}
        {meta.agentLabel && <span>{meta.agentLabel}</span>}
        {meta.age && <span className="card-conclusion__age">{meta.age}</span>}
      </span>
      {hint && <span className="card-conclusion__hint">{hint}</span>}
    </div>
  )
}

/** One-line summary on the card face; hover reveals the full conclusion on web,
 * and a compact icon opens a refined bottom sheet on mobile or touch screens. */
export function CardSummary({ id, detail, hasDetail, meta, children }: CardSummaryProps) {
  const [sheetOpen, setSheetOpen] = useState(false)
  if (!hasDetail) {
    return <div className="card__body" id={id}>{children}</div>
  }
  return (
    <div className="card__summary-wrap">
      <HoverCard.Root openDelay={220} closeDelay={180}>
        <HoverCard.Trigger asChild>
          <div className="card__body" id={id} data-has-detail="true">
            {children}
          </div>
        </HoverCard.Trigger>
        <HoverCard.Portal>
          <HoverCard.Content
            className="card-conclusion-pop"
            data-tone={meta.statusTone}
            side="bottom"
            align="start"
            sideOffset={8}
            collisionPadding={16}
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
}
