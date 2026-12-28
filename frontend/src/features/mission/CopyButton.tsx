/** Small local copy control for finished turns and rich Markdown blocks. No vendor strings. */
import { useEffect, useRef, useState } from 'react'
import { Check, Copy } from 'lucide-react'
import { COPY_FEEDBACK_MS, copyText } from '../../lib/clipboard'
import { pushStatusToast } from '../../ui/CraftToast'

export function CopyButton({
  text,
  className = '',
  label = '复制',
  copiedLabel = '已复制',
  title,
}: {
  readonly text: string
  readonly className?: string
  readonly label?: string
  readonly copiedLabel?: string
  readonly title?: string
}) {
  const [copied, setCopied] = useState(false)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current) }, [])
  const onClick = () => {
    void copyText(text).then(() => {
      setCopied(true)
      pushStatusToast(copiedLabel, 'ok', 2800)
      if (timer.current) clearTimeout(timer.current)
      timer.current = setTimeout(() => setCopied(false), COPY_FEEDBACK_MS)
    }).catch(() => setCopied(false))
  }
  return (
    <button
      type="button"
      className={`copy-button ${className}`.trim()}
      data-copy-state={copied ? 'copied' : 'idle'}
      aria-label={copied ? copiedLabel : label}
      title={title ?? (copied ? copiedLabel : label)}
      disabled={copied}
      onClick={onClick}
    >
      {copied ? <Check size={13} aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />}
    </button>
  )
}
