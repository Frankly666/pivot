import remarkCjkFriendly from 'remark-cjk-friendly/parseOnly'
import remarkGfm from 'remark-gfm'
import type { Blockquote, Nodes, Root } from 'mdast'
import type { Pluggable, PluggableList } from 'unified'
import { remarkAutolinkLiteralProseBoundary } from './remarkAutolinkLiteralProseBoundary'

const CALLOUT_KINDS = ['note', 'tip', 'important', 'warning', 'caution'] as const
type CalloutKind = (typeof CALLOUT_KINDS)[number]
const CALLOUT_MARKER = /^\[!([a-z]+)\](?:\r?\n|$)/i

function calloutKind(value: unknown): CalloutKind | null {
  return CALLOUT_KINDS.find((kind) => kind === value) ?? null
}

function takeCalloutMarker(node: Blockquote): CalloutKind | null {
  const paragraph = node.children[0]
  const text = paragraph?.type === 'paragraph' ? paragraph.children[0] : undefined
  if (paragraph?.type !== 'paragraph' || text?.type !== 'text') return null
  const match = CALLOUT_MARKER.exec(text.value)
  const kind = calloutKind(match?.[1]?.toLowerCase())
  if (!match || !kind) return null
  const remainder = text.value.slice(match[0].length)
  if (remainder) text.value = remainder
  else if (match[0].endsWith('\n') || paragraph.children.length === 1) {
    paragraph.children.shift()
    if (paragraph.children.length === 0) node.children.shift()
  } else return null
  return kind
}

function markCallouts(node: Nodes): void {
  if ('children' in node) node.children.forEach(markCallouts)
  if (node.type !== 'blockquote') return
  const kind = takeCalloutMarker(node)
  if (kind) node.data = { ...node.data, hProperties: { ...node.data?.hProperties, dataCallout: kind } }
}

type MarkdownNode = { type: string; value?: string; children?: MarkdownNode[] }
function addBreaks(value: string, out: MarkdownNode[]): void {
  let start = 0
  for (let index = 0; index < value.length; index += 1) {
    const code = value.charCodeAt(index)
    if (code !== 10 && code !== 13) continue
    if (index > start) out.push({ type: 'text', value: value.slice(start, index) })
    out.push({ type: 'break' })
    if (code === 13 && value.charCodeAt(index + 1) === 10) index += 1
    start = index + 1
  }
  if (start < value.length) out.push({ type: 'text', value: value.slice(start) })
}
function replaceBreaks(root: MarkdownNode): void {
  const stack: MarkdownNode[] = [root]
  while (stack.length) {
    const parent = stack.pop()
    const children = parent?.children
    if (!children) continue
    let next: MarkdownNode[] | null = null
    for (let index = 0; index < children.length; index += 1) {
      const child = children[index]
      if (!child) continue
      if (child.type === 'text' && child.value?.match(/[\r\n]/)) {
        next ??= children.slice(0, index)
        addBreaks(child.value, next)
      } else {
        next?.push(child)
        if (child.children) stack.push(child)
      }
    }
    if (next) parent.children = next
  }
}

const remarkGitHubCallouts = () => (tree: Root) => markCallouts(tree)
const remarkLineBreaks = () => (tree: Root) => replaceBreaks(tree)
const commentMarkdownParsePlugins = [remarkGfm, remarkCjkFriendly, remarkAutolinkLiteralProseBoundary] satisfies PluggableList

export const commentMarkdownRemarkPlugins = [
  ...commentMarkdownParsePlugins,
  remarkGitHubCallouts,
  remarkLineBreaks,
]
export const doubleTildeStrikethrough: Pluggable = [remarkGfm, { singleTilde: false }]
