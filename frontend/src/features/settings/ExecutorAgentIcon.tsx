/** Per-class glyph for executors settings. Own SVG assets — no competitor brand logos. */
import type { CSSProperties } from 'react'
import claudeCodeIcon from '../../assets/executors/claude-code.svg'
import codexIcon from '../../assets/executors/codex.svg'
import piIcon from '../../assets/executors/pi.svg'

const SIZE_DEFAULT = 32

const ICONS: Readonly<Record<string, string>> = {
  'claude-code': claudeCodeIcon,
  codex: codexIcon,
  pi: piIcon,
}

const LABELS: Readonly<Record<string, string>> = {
  'claude-code': 'Claude Code',
  codex: 'Codex',
  pi: 'Pi',
}

interface Props {
  readonly executorClass: string
  readonly size?: 28 | 32
  readonly className?: string
}

export default function ExecutorAgentIcon({ executorClass, size = SIZE_DEFAULT, className }: Props) {
  const src = ICONS[executorClass]
  const label = LABELS[executorClass] ?? executorClass
  const style: CSSProperties = { width: size, height: size }
  if (src) {
    return (
      <span className={`settings-exec-icon${className ? ` ${className}` : ''}`} style={style} role="img" aria-label={label}>
        <img src={src} width={size} height={size} alt="" draggable={false} />
      </span>
    )
  }
  const letter = (executorClass || '?').slice(0, 1).toUpperCase()
  return (
    <span className={`settings-exec-icon settings-exec-icon--fallback${className ? ` ${className}` : ''}`} style={style} role="img" aria-label={label || letter}>
      <span aria-hidden="true">{letter}</span>
    </span>
  )
}

/** UI-only model label; strips known vendor prefixes. */
export function friendlyModelLabel(model: string): string {
  const raw = (model || '').trim()
  if (!raw) return '自定义模型'
  if (raw === 'workbuddy/hy4std') return '混元4 标准'
  if (raw === 'workbuddy/hy4flash') return '混元4 快速'
  for (const prefix of ['magpie/workbuddy/', 'workbuddy/', 'magpie/'] as const) {
    if (raw.startsWith(prefix)) {
      const rest = raw.slice(prefix.length)
      if (rest === 'hy4std') return '混元4 标准'
      if (rest === 'hy4flash') return '混元4 快速'
      return rest || '自定义模型'
    }
  }
  if (raw.includes('/')) return '自定义模型'
  return raw
}
