/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-lib__markdown.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:144 (data-act="set")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/**
 * Lightweight Markdown → React elements. No dependency, no innerHTML: every piece is a React node,
 * so text is escaped by React and a link can only ever be an `http`/`https` anchor.
 *
 * Blocks: fenced code, ATX headings (#..######), unordered / ordered lists, GFM pipe tables, paragraphs.
 * Inline: **bold**, `code`, [label](url). Card summaries use `renderInline` only.
 */

import { tokenizeCode } from './codeHighlight'
import { useLayoutEffect, useRef, type ReactNode } from 'react'
import { CopyButton } from '../features/mission/CopyButton'

/** Neutral BEM hooks for the enhanced Markdown chrome (no vendor class names). */
export const MD_CODE_CLASS = 'md-code'
export const MD_CODE_HEADER_CLASS = 'md-code__header'
export const MD_TABLE_SCROLL_CLASS = 'chat-md-table'

const INLINE = /\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]*)\]\(([^)\s]+)\)/g
const FENCE = /^\s*(`{3,}|~{3,})\s*([\w.+-]*)\s*$/
const HEADING = /^(#{1,6})\s+(.*)$/
const UNORDERED = /^\s*[-*+]\s+(.*)$/
const ORDERED = /^\s*\d+[.)]\s+(.*)$/
const MAX_HEADING_LEVEL = 3
const TABLE_DELIMITER = /^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$/

/** Only plain web links are turned into anchors; anything else stays literal text. */
export function isSafeLink(url: string): boolean {
  return /^https?:\/\/[^\s]+$/i.test(url)
}

function link(label: string, url: string, key: string): ReactNode {
  if (!isSafeLink(url)) return label || url
  return <a key={key} href={url} target="_blank" rel="noreferrer">{label || url}</a>
}

/** Block markers of a multi-line text flattened for a one-line summary: headings, fences, quotes, list bullets.
 * GFM task-list checkboxes (`- [ ]`, `- [x]`, `* [ ]`, `+ [ ]`, `1. [ ]`) are dropped too. */
const BLOCK_PREFIX = /^\s*(?:#{1,6}\s+|(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s*)?|>\s*)/
const LIST_LINE = /^\s*(?:[-*+]|\d+[.)])\s+/
const FENCE_LINE = /^\s*(?:`{3,}|~{3,}).*$/

/** Card summaries are one clampable line of inline text: drop block markers, keep the words.
 * A list under a `:` / `：` lead-in reads as one dot-separated run of inline items. */
export function flattenForSummary(text: string): string {
  const lines = text.replace(/\r\n?/g, '\n').split('\n')
  const kept: { readonly text: string; readonly list: boolean }[] = []
  let inFence = false
  for (const line of lines) {
    if (FENCE_LINE.test(line)) { inFence = !inFence; continue }
    if (inFence || TABLE_DELIMITER.test(line)) continue
    const clean = line.replace(BLOCK_PREFIX, '').replace(/\s*\|\s*/g, ' · ').replace(/^\s*·\s*/, '').replace(/\s*·\s*$/, '').trim()
    if (clean) kept.push({ text: clean, list: LIST_LINE.test(line) })
  }
  let out = ''
  for (let index = 0; index < kept.length; index += 1) {
    const entry = kept[index]
    if (index === 0) { out = entry.text; continue }
    // A dot-separated run starts after a `:` / `：` lead-in and continues through
    // consecutive list items (so a whole task list reads as one inline run).
    const previous = kept[index - 1]
    const afterColon = entry.list && (/[:：]$/.test(previous.text) || (previous.list && out.endsWith(' · ' + previous.text)))
    out += `${afterColon ? ' · ' : ' '}${entry.text}`
  }
  return out.replace(/\s+/g, ' ').trim()
}

/** Inline-only rendering: bold, code and links. Used for card summaries and single-line facts. */
export function renderInline(text: string): ReactNode[] {
  const nodes: ReactNode[] = []
  let last = 0
  for (const match of text.matchAll(INLINE)) {
    const at = match.index ?? 0
    if (at > last) nodes.push(text.slice(last, at))
    const [, bold, code, label, url] = match
    if (bold !== undefined) nodes.push(<strong key={`b${at}`}>{bold}</strong>)
    else if (code !== undefined) nodes.push(<code key={`c${at}`} className="md-inline-code">{code}</code>)
    else nodes.push(link(label ?? '', url ?? '', `l${at}`))
    last = at + match[0].length
  }
  if (last < text.length) nodes.push(text.slice(last))
  return nodes
}

/** Inline rendering for a clamped summary: block markers are stripped first, then inline syntax is rendered. */
export function renderSummary(text: string): ReactNode[] {
  return renderInline(flattenForSummary(text))
}

type Block =
  | { readonly kind: 'code'; readonly lang: string; readonly lines: readonly string[] }
  | { readonly kind: 'heading'; readonly level: number; readonly text: string }
  | { readonly kind: 'list'; readonly ordered: boolean; readonly items: readonly string[] }
  | { readonly kind: 'table'; readonly head: readonly string[]; readonly rows: readonly (readonly string[])[] }
  | { readonly kind: 'paragraph'; readonly lines: readonly string[] }

function isListLine(line: string): boolean {
  return UNORDERED.test(line) || ORDERED.test(line)
}

function isTableRow(line: string): boolean {
  return line.includes('|') && line.trim() !== ''
}

function splitRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '')
  return trimmed.split('|').map((cell) => cell.trim())
}

/** A header row followed by a `|---|` delimiter row starts a GFM table. */
function startsTable(lines: readonly string[], index: number): boolean {
  return index + 1 < lines.length && isTableRow(lines[index]) && TABLE_DELIMITER.test(lines[index + 1])
}

function parseBlocks(source: string): Block[] {
  const lines = source.replace(/\r\n?/g, '\n').split('\n')
  const blocks: Block[] = []
  let index = 0
  while (index < lines.length) {
    const line = lines[index]
    const fence = FENCE.exec(line)
    if (fence) {
      const marker = fence[1][0]
      const body: string[] = []
      index += 1
      while (index < lines.length && !new RegExp(`^\\s*${marker}{3,}\\s*$`).test(lines[index])) {
        body.push(lines[index])
        index += 1
      }
      index += 1
      blocks.push({ kind: 'code', lang: fence[2], lines: body })
      continue
    }
    if (!line.trim()) {
      index += 1
      continue
    }
    const heading = HEADING.exec(line)
    if (heading) {
      blocks.push({ kind: 'heading', level: heading[1].length, text: heading[2].trim() })
      index += 1
      continue
    }
    if (startsTable(lines, index)) {
      const head = splitRow(lines[index])
      const rows: string[][] = []
      index += 2
      while (index < lines.length && isTableRow(lines[index]) && !TABLE_DELIMITER.test(lines[index])) {
        rows.push(splitRow(lines[index]))
        index += 1
      }
      blocks.push({ kind: 'table', head, rows })
      continue
    }
    if (isListLine(line)) {
      const ordered = ORDERED.test(line)
      const items: string[] = []
      while (index < lines.length && isListLine(lines[index])) {
        const item = (ordered ? ORDERED : UNORDERED).exec(lines[index])
        items.push(item?.[1] ?? '')
        index += 1
      }
      blocks.push({ kind: 'list', ordered, items })
      continue
    }
    const paragraph: string[] = []
    while (index < lines.length && lines[index].trim() && !FENCE.test(lines[index]) && !HEADING.test(lines[index]) && !isListLine(lines[index]) && !startsTable(lines, index)) {
      paragraph.push(lines[index])
      index += 1
    }
    blocks.push({ kind: 'paragraph', lines: paragraph })
  }
  return blocks
}

/** GFM pipe rows back to Markdown source, so the table copy is plain text, never markup. */
export function tableToMarkdown(head: readonly string[], rows: readonly (readonly string[])[]): string {
  const line = (cells: readonly string[]) => `| ${head.map((_, at) => cells[at] ?? '').join(' | ')} |`
  return [line(head), `| ${head.map(() => '---').join(' | ')} |`, ...rows.map(line)].join('\n')
}

function renderBlock(block: Block, key: number): ReactNode {
  if (block.kind === 'code') {
    const text = block.lines.join('\n')
    return (
      <div key={key} className="md-code" data-lang={block.lang || undefined}>
        <div className="md-code__header">
          <span className="md-code__lang">{block.lang || '纯文本'}</span>
          <CopyButton className="md-code__copy" text={text} label="复制代码" copiedLabel="已复制代码" />
        </div>
        <CodeScroll text={text} lang={block.lang} />
      </div>
    )
  }
  if (block.kind === 'heading') {
    const Tag = `h${Math.min(block.level + 1, MAX_HEADING_LEVEL + 1)}` as 'h2' | 'h3' | 'h4'
    return <Tag key={key} className="md-heading">{renderInline(block.text)}</Tag>
  }
  if (block.kind === 'list') {
    const Tag = block.ordered ? 'ol' : 'ul'
    return (
      <Tag key={key} className="md-list">
        {block.items.map((item, at) => <li key={at}>{renderInline(item)}</li>)}
      </Tag>
    )
  }
  if (block.kind === 'table') {
    const table = (
      <table className="md-table">
        <thead><tr>{block.head.map((cell, at) => <th key={at}>{renderInline(cell)}</th>)}</tr></thead>
        <tbody>
          {block.rows.map((row, at) => (
            <tr key={at}>{block.head.map((_, column) => <td key={column}>{renderInline(row[column] ?? '')}</td>)}</tr>
          ))}
        </tbody>
      </table>
    )
    return (
      <div key={key} className="md-table-wrap">
        <TableScroll>{table}</TableScroll>
        <div className="md-table-wrap__foot">
          <CopyButton className="md-table-wrap__copy" text={tableToMarkdown(block.head, block.rows)} label="复制表格" copiedLabel="已复制表格" title="复制为 Markdown" />
        </div>
      </div>
    )
  }
  return (
    <p key={key} className="md-paragraph">
      {block.lines.map((line, at) => (
        <span key={at}>
          {at > 0 ? <br /> : null}
          {renderInline(line)}
        </span>
      ))}
    </p>
  )
}

function CodeScroll({ text, lang }: { readonly text: string; readonly lang?: string }) {
  const ref = useRef<HTMLPreElement>(null)
  useLayoutEffect(() => {
    const node = ref.current
    if (!node) return
    const sync = () => {
      const max = Math.max(0, node.scrollWidth - node.clientWidth)
      node.dataset.scrollLeft = node.scrollLeft > 1 ? 'true' : 'false'
      node.dataset.scrollRight = node.scrollLeft < max - 1 ? 'true' : 'false'
    }
    sync()
    node.addEventListener('scroll', sync, { passive: true })
    const resize = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(sync) : null
    resize?.observe(node)
    return () => {
      node.removeEventListener('scroll', sync)
      resize?.disconnect()
    }
  }, [text])
  const tokens = tokenizeCode(text, lang)
  return (
    <pre ref={ref} className="md-code__pre">
      <code className="md-code__text">
        {tokens.map((tok, i) =>
          tok.kind === 'plain' ? tok.text : <span key={i} data-md-tok={tok.kind}>{tok.text}</span>
        )}
      </code>
    </pre>
  )
}

function TableScroll({ children }: { readonly children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const node = ref.current
    if (!node) return
    const sync = () => {
      const max = Math.max(0, node.scrollWidth - node.clientWidth)
      node.dataset.scrollLeft = node.scrollLeft > 1 ? 'true' : 'false'
      node.dataset.scrollRight = node.scrollLeft < max - 1 ? 'true' : 'false'
    }
    sync()
    const raf = requestAnimationFrame(sync)
    void document.fonts?.ready?.then(sync)
    node.addEventListener('scroll', sync, { passive: true })
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(sync) : null
    ro?.observe(node)
    if (node.firstElementChild) ro?.observe(node.firstElementChild)
    return () => {
      cancelAnimationFrame(raf)
      node.removeEventListener('scroll', sync)
      ro?.disconnect()
    }
  }, [])
  return <div ref={ref} className={`${MD_TABLE_SCROLL_CLASS} md-table-scroll`} role="region" aria-label="可横向滚动的表格" tabIndex={0}>{children}</div>
}

/** Block-level rendering for the latest result and the inline report body. */
export function renderMarkdown(source: string): ReactNode[] {
  return parseBlocks(source).map(renderBlock)
}

export function Markdown({ text, className }: { readonly text: string; readonly className?: string }) {
  return <div className={className ? `md ${className}` : 'md'}>{renderMarkdown(text)}</div>
}

/** Inline-only component: card summaries stay one clampable text box. */
export function InlineMarkdown({ text, className }: { readonly text: string; readonly className?: string }) {
  return <span className={className}>{renderInline(text)}</span>
}

/** Clamped card summary: one line of inline Markdown, never block elements. */
export function SummaryMarkdown({ text, className }: { readonly text: string; readonly className?: string }) {
  return <span className={className}>{renderSummary(text)}</span>
}
