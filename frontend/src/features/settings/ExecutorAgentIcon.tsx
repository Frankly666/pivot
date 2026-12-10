/** Real @lobehub/icons marks per executor class (SA-24 ICON-MAP); letter avatar only for unknown ids. */
import type { CSSProperties } from 'react'
import { LOBE_MARKS } from '../../vendor/lobe-icons/index'
import { CATALOG_LABELS, catalogEntry } from './executorCatalog'

const SIZE_DEFAULT = 32
export type IconSize = 20 | 28 | 32 | 40 | 48

interface Props {
  readonly executorClass: string
  readonly size?: IconSize
  readonly className?: string
}

export default function ExecutorAgentIcon({ executorClass, size = SIZE_DEFAULT, className }: Props) {
  /* SA-84 #4 · the mark is the vendored LobeHub component itself (vendor/lobe-icons/*.mjs:
   * ClaudeCode-Color / Codex-Color / Pi-Mono / Cursor-Mono …) — nothing is drawn here. A class id
   * that is not a LOBE_MARKS key resolves through the catalog entry's iconKey. */
  const Icon = LOBE_MARKS[executorClass] ?? LOBE_MARKS[catalogEntry(executorClass)?.iconKey ?? '']
  const label = CATALOG_LABELS[executorClass] ?? executorClass
  const style: CSSProperties = { width: size, height: size }
  const bare = Boolean(className && className.includes('worker-mark-20'))
  const slot = bare
    ? `worker-mark-20${className && className !== 'worker-mark-20' ? ` ${className}` : ''}`
    : `settings-exec-icon worker-mark-20${className ? ` ${className}` : ''}`
  if (Icon) {
    return (
      <span className={slot} style={style} role="img" aria-label={label}>
        <Icon size={size} aria-hidden="true" />
      </span>
    )
  }
  const letter = (executorClass || '?').slice(0, 1).toUpperCase()
  return (
    <span className={`${slot} worker-mark-20--fallback settings-exec-icon--fallback`} style={style} role="img" aria-label={label || letter}>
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
