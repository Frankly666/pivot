import { useEffect, useRef, useState } from 'react'
import { Check, ChevronDown, Copy } from 'lucide-react'
import { copyText } from '../../lib/clipboard'
import './markdownCodeBlock.css'

export interface MarkdownCodeBlockProps {
  readonly code: string
  readonly language?: string
}

function CodeCopyButton({ code }: { readonly code: string }) {
  const [copied, setCopied] = useState(false)
  const timer = useRef<number | null>(null)
  const mounted = useRef(true)
  useEffect(() => () => {
    mounted.current = false
    if (timer.current !== null) window.clearTimeout(timer.current)
  }, [])
  const copy = () => {
    void copyText(code).then(() => {
      if (!mounted.current) return
      setCopied(true)
      if (timer.current !== null) window.clearTimeout(timer.current)
      timer.current = window.setTimeout(() => {
        timer.current = null
        if (mounted.current) setCopied(false)
      }, 1800)
    }).catch(() => {
      if (mounted.current) setCopied(false)
    })
  }
  return <button type="button" className="md-code-block__copy" data-copy-state={copied ? 'copied' : 'idle'} aria-label={copied ? '已复制' : '复制代码'} onClick={copy}>{copied ? <><Check size={13} aria-hidden />已复制</> : <><Copy size={13} aria-hidden />复制代码</>}</button>
}

export function MarkdownCodeBlock({ code, language = '' }: MarkdownCodeBlockProps) {
  const lines = code ? code.split('\n') : ['']
  const long = lines.length > 18
  const [expanded, setExpanded] = useState(!long)
  return (
    <div className="md-code-block" data-collapsed={long && !expanded ? 'true' : undefined} data-lang={language || undefined}>
      <div className="md-code-block__header">
        <span className="md-code-block__label"><span className="md-code__lang">{language || '纯文本'}</span><small>{lines.length} 行</small></span>
        <CodeCopyButton code={code} />
      </div>
      <div className="md-code-block__viewport"><pre><code>{code}</code></pre></div>
      {long && <button type="button" className="md-code-block__toggle" aria-expanded={expanded} onClick={() => setExpanded(value => !value)}>
        {expanded ? <><ChevronDown size={13} aria-hidden />收起</> : <><ChevronDown size={13} aria-hidden />展开全部 {lines.length} 行</>}
      </button>}
    </div>
  )
}

export function MarkdownCode({ children, className, inline }: {
  readonly children?: React.ReactNode
  readonly className?: string
  readonly inline?: boolean
}) {
  const raw = String(children ?? '')
  const code = raw.replace(/\n$/, '')
  const language = className?.match(/language-([^\s]+)/)?.[1]
  const fenced = inline === false || Boolean(language) || raw.includes('\n')
  if (!fenced) return <code dir="ltr" className="md-inline-code">{children}</code>
  return <MarkdownCodeBlock code={code} language={language} />
}

