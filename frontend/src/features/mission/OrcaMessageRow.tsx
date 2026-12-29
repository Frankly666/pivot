import { CheckCircle2, FileText, RotateCcw } from 'lucide-react'
import { isSafeLink } from '../../lib/markdown'
import { displaySummary, cleanMarkdownSnippet, isRedundantGateSummary } from './summaryText'
import { memo } from 'react'
import Markdown, { defaultUrlTransform } from 'react-markdown'
import { eventLabel, formatClock } from '../../lib/labels'
import { type PluggableList } from 'unified'
import { commentMarkdownRemarkPlugins, doubleTildeStrikethrough } from '../../vendor/orca/src/shared/markdown/comment-markdown-remark-plugins'
import { isSafeImageSrc } from '../../ui/attachmentPreview'
import { ChatMarkdownImage } from '../../ui/ChatMarkdownImage'
import { CopyButton } from './CopyButton'
import { PromptBubble } from './PromptBubble'
import { type OrcaChatMessage } from './orcaChatAdapter'
import { isProbeMarkerPath } from './EventEvidence'
import { StickyTableScroll } from '../../ui/StickyTableScroll'
import { useSmoothStream } from '../../ui/useSmoothStream'
import './orcaMessage.css'

export function chatEventLabel(kind: string) {
  if (kind === 'leased' || kind === 'job_leased') return '领取任务'
  return eventLabel(kind === 'created' ? 'task_created' : kind)
}

function eventTone(kind: string, superseded?: boolean): 'danger' | 'ok' | 'active' | 'neutral' {
  if (superseded) return 'neutral'
  if (['terminal_failure', 'transient_error', 'coordination_failed', 'event_rejected', 'upstream_failed', 'watchdog_blocked', 'failed'].includes(kind)) return 'danger'
  if (kind === 'completed') return 'ok'
  if (kind === 'leased' || kind === 'job_leased' || kind === 'artifact_registered') return 'active'
  return 'neutral'
}

// Stable renderer props let unchanged messages skip parsing on stream updates.
const ReactMarkdown = memo(Markdown)
const markdownUrlTransform = (url: string, key: string) =>
  key === 'src' ? (isSafeImageSrc(url) ? url.trim() : '') : defaultUrlTransform(url)

/** Orca's markdown stack, used unchanged: `commentMarkdownRemarkPlugins`
 * (shared/markdown/comment-markdown-remark-plugins.ts:8-12) spreads
 * `commentMarkdownParsePlugins` (`remarkGfm`, `remarkCjkFriendly`,
 * `remarkAutolinkLiteralProseBoundary`) and appends `remarkGitHubCallouts`
 * and `remarkLineBreaks`; `CommentMarkdown` passes it to react-markdown as
 * `remarkPlugins`. Agents' text strikes only ~~double~~ tildes:
 * `NativeChatMarkdown` passes `singleTildeStrikethrough={false}`, which makes
 * `CommentMarkdown` append `doubleTildeStrikethrough` to that same list
 * (unified merges its `remark-gfm` options into the shared entry). */
const COMMENT_MARKDOWN_REMARK_PLUGINS: PluggableList = [
  ...commentMarkdownRemarkPlugins,
  doubleTildeStrikethrough,
]

type MarkdownCodeProps = React.HTMLAttributes<HTMLElement> & {
  readonly inline?: boolean
  readonly node?: { readonly properties?: Record<string, unknown> }
}

function MarkdownCode({ children, className, inline }: MarkdownCodeProps) {
  const text = String(children ?? '').replace(/\n$/, '')
  const language = typeof className === 'string' && className.match(/language-([^\s]+)/)?.[1]
  // react-markdown v10 no longer types `inline`, while older versions passed it.
  // The newline/className fallback keeps fenced blocks recognizable across both.
  const fenced = inline === false || Boolean(language) || String(children ?? '').includes('\n')
  if (!fenced) return <code dir="ltr" className="rounded bg-accent px-1.5 py-0.5 font-mono text-[0.92em] [overflow-wrap:anywhere]">{children}</code>
  return (
    <div className="md-code" data-lang={language || undefined}>
      <div className="md-code__header">
        <span className="md-code__lang">{language || '纯文本'}</span>
        <CopyButton className="md-code__copy" text={text} label="复制代码" copiedLabel="已复制代码" />
      </div>
      <pre className="md-code__pre"><code className="md-code__text">{text}</code></pre>
    </div>
  )
}

/** Orca's `createDocumentCommentMarkdownComponents`
 * (comment-markdown-element-renderers.tsx:252-338) + the chat's
 * `NATIVE_CHAT_TEXT_BLOCK_COMPONENTS` (NativeChatMarkdown.tsx:126-148), with
 * the chat's `native-chat-markdown` class + `native-chat-markdown.css`.
 * Orca's Electron-only code/math/mermaid/file-link/media renderers are not
 * presentable from kernel text; `MARKDOWN_TABLE_CELL_COMPONENTS` keeps the
 * cells' direction and spans as Orca does. */
const DOCUMENT_MARKDOWN_COMPONENTS = {
  p: ({ children }: { children?: React.ReactNode }) => <p className="my-2.5 first:mt-0 last:mb-0">{children}</p>,
  a: ({ href, children }: { href?: string; children?: React.ReactNode }) =>
    !href || !isSafeLink(href) ? <>{children}</> : <a href={href} target="_blank" rel="noreferrer" className="break-all text-primary underline underline-offset-2 hover:text-primary/80">{children}</a>,
  img: ({ src, alt }: { src?: string; alt?: string }) => <ChatMarkdownImage src={src} alt={alt} />,
  ul: ({ children }: { children?: React.ReactNode }) => <ul className="my-2.5 ms-5 list-disc space-y-0.75">{children}</ul>,
  ol: ({ children, start }: { children?: React.ReactNode; start?: number }) => <ol start={start} className="my-2.5 ms-5 list-decimal space-y-0.75">{children}</ol>,
  li: ({ children }: { children?: React.ReactNode }) => <li className="[&>input]:pointer-events-none">{children}</li>,
  h1: ({ children }: { children?: React.ReactNode }) => <h1 className="mb-2 mt-4 text-[18px] font-semibold leading-tight first:mt-0">{children}</h1>,
  h2: ({ children }: { children?: React.ReactNode }) => <h2 className="mb-2 mt-4 text-[16px] font-semibold leading-tight first:mt-0">{children}</h2>,
  h3: ({ children }: { children?: React.ReactNode }) => <h3 className="mb-2 mt-3 text-[15px] font-semibold leading-tight first:mt-0">{children}</h3>,
  h4: ({ children }: { children?: React.ReactNode }) => <h4 className="mb-1 mt-3 font-semibold first:mt-0">{children}</h4>,
  h5: ({ children }: { children?: React.ReactNode }) => <h5 className="mb-1 mt-3 font-semibold first:mt-0">{children}</h5>,
  h6: ({ children }: { children?: React.ReactNode }) => <h6 className="mb-1 mt-3 font-semibold first:mt-0">{children}</h6>,
  hr: () => <hr className="my-4 border-border/60" />,
  blockquote: ({ children }: { children?: React.ReactNode }) => <blockquote className="my-3 border-s-2 border-border/70 ps-3 text-muted-foreground">{children}</blockquote>,
  pre: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  code: (props: MarkdownCodeProps) => <MarkdownCode {...props} />,
  table: ({ children }: { children?: React.ReactNode }) => (
    <StickyTableScroll className="my-3 max-w-full rounded-md border border-border/60">
      <table style={{ width: '100%' }} className="min-w-full border-collapse text-[13px] [&_td]:border [&_td]:border-border/50 [&_td]:px-2 [&_td]:py-1.5 [&_th]:border [&_th]:border-border/50 [&_th]:bg-muted/60 [&_th]:px-2 [&_th]:py-1.5 [&_th]:text-start [&_th]:font-semibold">{children}</table>
    </StickyTableScroll>
  ),
  th: ({ style, colSpan, rowSpan, children }: { style?: React.CSSProperties; colSpan?: number; rowSpan?: number; children?: React.ReactNode }) =>
    <th style={style} colSpan={colSpan} rowSpan={rowSpan}>{children}</th>,
  td: ({ style, colSpan, rowSpan, children }: { style?: React.CSSProperties; colSpan?: number; rowSpan?: number; children?: React.ReactNode }) =>
    <td style={style} colSpan={colSpan} rowSpan={rowSpan}>{children}</td>,
}

/** NativeChatUserBubble.tsx:4-21 / NativeChatAssistantMessageRow.tsx:100-129.
 * The user bubble draws its prompt through `NativeChatUserMessageBody` →
 * `NativeChatMarkdown` (`variant="document"`, `className="text-sm"`), inside
 * `NativeChatUserMessageFold`'s `-mx-3.5 px-3.5` wrapper. Pivot2 has no
 * image/text attachments or long-prompt fold state, so those wrappers draw
 * their `children` as Orca does when nothing folds. */
function formatWorkedMeta(seconds?: number | null): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds <= 0) return ''
  if (seconds < 60) return `已工作 ${seconds} 秒`
  const mins = Math.floor(seconds / 60)
  const rem = seconds % 60
  return rem ? `已工作 ${mins} 分 ${rem} 秒` : `已工作 ${mins} 分钟`
}

function AssistantMessageBody({
  text, streaming, reveal, hideCopy, workedSeconds, onRegenerate,
}: {
  readonly text: string
  readonly streaming: boolean
  readonly reveal: boolean
  readonly hideCopy: boolean
  readonly workedSeconds?: number | null
  readonly onRegenerate?: () => void
}) {
  const smoothed = useSmoothStream(text, streaming || reveal)
  const meta = !streaming && !smoothed.streaming ? formatWorkedMeta(workedSeconds) : ''
  const showBar = !streaming && !hideCopy && text.trim().length > 0
  return (
    <div className="group relative max-w-full select-text text-sm leading-relaxed text-chat-foreground" data-chat-message="assistant" data-streaming={streaming ? 'true' : undefined}>
      <div className="native-chat-markdown text-sm break-words">
        {smoothed.streaming ? (
          <p className="my-2.5 first:mt-0 last:mb-0 whitespace-pre-wrap">
            {smoothed.stable}
            {smoothed.tail && <span className="p2-stream-tail">{smoothed.tail}</span>}
          </p>
        ) : (
          <ReactMarkdown urlTransform={markdownUrlTransform} remarkPlugins={COMMENT_MARKDOWN_REMARK_PLUGINS} components={DOCUMENT_MARKDOWN_COMPONENTS}>{text}</ReactMarkdown>
        )}
      </div>
      {showBar && (
        <div className="orca-msg-actions">
          <CopyButton className="orca-message__copy" text={text} label="复制回答" copiedLabel="已复制回答" />
          {onRegenerate && (
            <button type="button" className="orca-msg-action" onClick={onRegenerate} aria-label="重新生成" title="重新生成">
              <RotateCcw size={12} aria-hidden />
              <span>重新生成</span>
            </button>
          )}
          {meta && <span className="orca-msg-actions__meta">{meta}</span>}
        </div>
      )}
      {streaming && <span className="orca-message__cursor" aria-hidden="true" />}
    </div>
  )
}

export function OrcaMessageRow({
  message, conclusion, artifactCount = 0, onOpenDeliverables, streaming = false, reveal = false, hideCopy = false, workedSeconds, onRegenerate, onReedit, onEditSubmit, editHint, allowAttachmentEdit, onRetry, forceShowActions,
}: {
  readonly message: OrcaChatMessage
  readonly conclusion?: 'delivered' | 'reply'
  readonly artifactCount?: number
  readonly onOpenDeliverables?: () => void
  readonly streaming?: boolean
  readonly reveal?: boolean
  readonly hideCopy?: boolean
  readonly workedSeconds?: number | null
  readonly onRegenerate?: () => void
  readonly onReedit?: (text: string) => void
  readonly onEditSubmit?: (nextText: string, keptHandles: readonly string[]) => void | Promise<void>
  readonly editHint?: string
  readonly allowAttachmentEdit?: boolean
  readonly onRetry?: () => void
  readonly forceShowActions?: boolean
}) {
  const event = message.event
  if (event) {
    const label = chatEventLabel(event.kind)
    const summary = displaySummary(event.summary).replace(/^Worker (.+) 已领取任务$/, '$1')
      .replace(/^(创建任务|产物已登记)\s+/, '')
    const showLabel = event.kind !== 'progress'
    const visiblePath = event.path && !isProbeMarkerPath(event.path) ? event.path : undefined
    const bodySummary = isRedundantGateSummary(event.kind, summary) ? '' : summary
    if (!showLabel && (!bodySummary.trim() || bodySummary.trim() === label) && !visiblePath) return null
    const cleanSummary = cleanMarkdownSnippet(bodySummary)
    const richSummary = event.kind === 'completed' && cleanSummary.length > 0
    if (conclusion && richSummary) {
      const clock = formatClock(event.occurred_at)
      return <article className="pivot-conclusion" data-chat-conclusion={conclusion} data-tone={conclusion === 'delivered' ? 'ok' : 'neutral'}>
        <header className="pivot-conclusion__head">
          <span className="pivot-conclusion__eyebrow">
            <CheckCircle2 size={14} aria-hidden />
            <strong>{conclusion === 'delivered' ? '交付结论' : '执行结果'}</strong>
          </span>
          <span className="pivot-conclusion__meta">
            {clock && <time dateTime={event.occurred_at} title={event.occurred_at}>{clock}</time>}
            <CopyButton text={bodySummary} />
          </span>
        </header>
        <div className="pivot-conclusion__body native-chat-markdown">
          <ReactMarkdown urlTransform={markdownUrlTransform} remarkPlugins={COMMENT_MARKDOWN_REMARK_PLUGINS} components={DOCUMENT_MARKDOWN_COMPONENTS}>{cleanSummary}</ReactMarkdown>
        </div>
        {artifactCount > 0 && onOpenDeliverables && (
          <footer className="pivot-conclusion__foot">
            <button type="button" className="pivot-conclusion__files" onClick={onOpenDeliverables}>
              <FileText size={13} aria-hidden />
              <span>原始报告 · {artifactCount}</span>
            </button>
          </footer>
        )}
      </article>
    }
    return <div className="pivot-step" data-step={event.kind} data-tone={eventTone(event.kind, event.superseded)}>
      <div className="pivot-step__body">
        <div className="pivot-step__head">
          {showLabel && <strong className="pivot-step__label">{label}</strong>}
          <time dateTime={event.occurred_at} title={event.occurred_at}>{formatClock(event.occurred_at)}</time>
        </div>
        {bodySummary && bodySummary !== label && (richSummary
          ? <div className="pivot-step-md native-chat-markdown"><ReactMarkdown urlTransform={markdownUrlTransform} remarkPlugins={COMMENT_MARKDOWN_REMARK_PLUGINS} components={DOCUMENT_MARKDOWN_COMPONENTS}>{cleanSummary}</ReactMarkdown></div>
          : <span className="pivot-step__text">{bodySummary}</span>)}
        {visiblePath && <code className="pivot-step__code">{visiblePath}{event.additions != null && `  +${event.additions}`}{event.deletions != null && `  −${event.deletions}`}</code>}
      </div>
    </div>
  }
  if (message.role === 'user') {
    return (
      <PromptBubble id={message.id} rawText={message.text} onReedit={onReedit} onEditSubmit={onEditSubmit}
        editHint={editHint} allowAttachmentEdit={allowAttachmentEdit} onRetry={onRetry}
        forceShowActions={forceShowActions} titles={message.attachmentTitles} attachments={message.attachments} body={
        <ReactMarkdown urlTransform={markdownUrlTransform} remarkPlugins={COMMENT_MARKDOWN_REMARK_PLUGINS} components={DOCUMENT_MARKDOWN_COMPONENTS}>{message.text}</ReactMarkdown>
      }>
        {message.retryCount
          ? <small className="delivery" role="status" data-delivery="retry">
              上次处理未完成，{message.delivery === 'processing' ? '正在' : '已安排'}第 {message.retryCount} 次重试
            </small>
          : message.delivery === 'pending' && <small className="delivery" role="status" data-delivery="pending">已排队</small>}
        {message.delivery === 'failed' && <small className="delivery" role="status" data-delivery="failed">处理失败</small>}
        {message.delivery === 'aborted' && <small className="delivery" role="status" data-delivery="aborted">已停止</small>}
      </PromptBubble>
    )
  }
  if (conclusion) {
    const clock = message.timestamp ? formatClock(new Date(message.timestamp).toISOString()) : ''
    return (
      <article className="pivot-conclusion" data-chat-conclusion={conclusion} data-tone={conclusion === 'delivered' ? 'ok' : 'neutral'} data-chat-message="assistant">
        <header className="pivot-conclusion__head">
          <span className="pivot-conclusion__eyebrow">
            {conclusion === 'delivered' && <CheckCircle2 size={14} aria-hidden />}
            <strong>{conclusion === 'delivered' ? '交付结论' : '协调答复'}</strong>
          </span>
          <span className="pivot-conclusion__meta">
            {clock && <time dateTime={new Date(message.timestamp).toISOString()}>{clock}</time>}
            <CopyButton text={message.text} />
          </span>
        </header>
        <div className="pivot-conclusion__body native-chat-markdown text-sm break-words">
          <ReactMarkdown urlTransform={markdownUrlTransform} remarkPlugins={COMMENT_MARKDOWN_REMARK_PLUGINS} components={DOCUMENT_MARKDOWN_COMPONENTS}>{message.text}</ReactMarkdown>
        </div>
        {conclusion === 'delivered' && artifactCount > 0 && onOpenDeliverables && (
          <footer className="pivot-conclusion__foot">
            <button type="button" className="pivot-conclusion__files" onClick={onOpenDeliverables}>
              <FileText size={13} aria-hidden />
              <span>原始报告 · {artifactCount}</span>
            </button>
          </footer>
        )}
      </article>
    )
  }
  return <AssistantMessageBody text={message.text} streaming={streaming} reveal={reveal} hideCopy={hideCopy} workedSeconds={workedSeconds} onRegenerate={onRegenerate} />
}
