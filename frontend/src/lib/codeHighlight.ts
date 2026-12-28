export type CodeTokenKind = 'plain' | 'comment' | 'str' | 'num' | 'kw' | 'prop' | 'fn'

export interface CodeToken {
  readonly kind: CodeTokenKind
  readonly text: string
}

const KEYWORDS = new Set([
  'const', 'let', 'var', 'function', 'return', 'import', 'export', 'from', 'type', 'interface',
  'if', 'else', 'for', 'while', 'switch', 'case', 'default', 'try', 'catch', 'finally', 'throw',
  'async', 'await', 'new', 'class', 'extends', 'implements', 'readonly', 'true', 'false', 'null',
  'undefined', 'def', 'elif', 'pass', 'none', 'True', 'False', 'None', 'and', 'or', 'not', 'in',
])

const CSS_TOKEN_RE = /(\/\*[\s\S]*?\*\/)|(--[a-zA-Z0-9_-]+)|([a-z-]+(?=\s*:))|('(?:\\.|[^'])*'|"(?:\\.|[^"])*")|(#[0-9a-fA-F]{3,8}\b|\b\d+(?:\.\d+)?(?:px|rem|em|%|ms|s|deg|vh|vw|dvh)?\b)|([a-zA-Z_-][a-zA-Z0-9_-]*(?=\())/g
const CODE_TOKEN_RE = /(\/\/[^\n]*|\/\*[\s\S]*?\*\/|#[^\n]*)|('(?:\\.|[^'])*'|"(?:\\.|[^"])*"|`(?:\\.|[^`])*`)|(\b\d+(?:\.\d+)?\b)|(\b[A-Za-z_][A-Za-z0-9_]*\b(?=\s*\())|(\b[A-Za-z_][A-Za-z0-9_]*\b)/g

function pushPlain(out: CodeToken[], text: string) {
  if (!text) return
  const prev = out[out.length - 1]
  if (prev && prev.kind === 'plain') {
    out[out.length - 1] = { kind: 'plain', text: prev.text + text }
  } else {
    out.push({ kind: 'plain', text })
  }
}

export function tokenizeCode(source: string, lang?: string): CodeToken[] {
  const normalized = (lang ?? '').trim().toLowerCase()
  const isCss = normalized === 'css' || normalized === 'scss' || normalized === 'less'
  const pattern = isCss ? CSS_TOKEN_RE : CODE_TOKEN_RE
  pattern.lastIndex = 0
  const tokens: CodeToken[] = []
  let cursor = 0
  let match: RegExpExecArray | null
  while ((match = pattern.exec(source)) !== null) {
    if (match.index > cursor) pushPlain(tokens, source.slice(cursor, match.index))
    const value = match[0]
    if (isCss) {
      if (match[1]) tokens.push({ kind: 'comment', text: value })
      else if (match[2] || match[3]) tokens.push({ kind: 'prop', text: value })
      else if (match[4]) tokens.push({ kind: 'str', text: value })
      else if (match[5]) tokens.push({ kind: 'num', text: value })
      else if (match[6]) tokens.push({ kind: 'fn', text: value })
      else pushPlain(tokens, value)
    } else {
      if (match[1]) tokens.push({ kind: 'comment', text: value })
      else if (match[2]) tokens.push({ kind: 'str', text: value })
      else if (match[3]) tokens.push({ kind: 'num', text: value })
      else if (match[4]) tokens.push({ kind: 'fn', text: value })
      else if (match[5] && KEYWORDS.has(match[5])) tokens.push({ kind: 'kw', text: value })
      else pushPlain(tokens, value)
    }
    cursor = pattern.lastIndex
  }
  if (cursor < source.length) pushPlain(tokens, source.slice(cursor))
  return tokens
}
