import { File, FileDiff, type FileDiffOptions } from '@pierre/diffs/react'
import { parseDiffFromFile, type FileOptions } from '@pierre/diffs'
import type { GitFileBody } from '../../contracts/gitEvidence'
import { useEffect, useMemo, type CSSProperties } from 'react'
import { NATIVE_CHAT_DIFF_RENDER_OPTIONS, warmNativeChatDiffHighlighter } from '../../vendor/orca/src/renderer/src/components/native-chat/tools/diffs/native-chat-diff-worker-pool'

// Orca v1.4.310 NativeChatDiffCardBody: same stacked classic diff,
// no inner file heading and matching chat tokens. No EditProvider or actions.
const diffOptions = {
  ...NATIVE_CHAT_DIFF_RENDER_OPTIONS,
  diffStyle: 'unified', disableFileHeader: true, hunkSeparators: 'simple',
  diffIndicators: 'classic',
  unsafeCSS: '[data-line],[data-no-newline],[data-gutter-buffer],[data-column-number]{--mix-light:0%;--mix-dark:0%}',
} as const
const style: CSSProperties & Record<`--${string}`, string> = {
  colorScheme: 'inherit',
  '--diffs-font-family': 'var(--chat-code-font-family, var(--font-mono))',
  '--diffs-font-size': 'var(--text-chat-code, 13px)',
  '--diffs-line-height': '1.625em',
  '--diffs-tab-size': '4',
  '--diffs-light-bg': 'transparent',
  '--diffs-dark-bg': 'transparent',
  '--diffs-bg-context-override': 'transparent',
  '--diffs-bg-context-gutter-override': 'transparent',
  '--diffs-bg-buffer-override': 'transparent',
  '--diffs-bg-separator-override': 'var(--chat-code-border)',
  '--diffs-light': 'var(--chat-foreground, var(--text-primary))',
  '--diffs-dark': 'var(--chat-foreground, var(--text-primary))',
  '--diffs-fg-number-override': 'var(--chat-foreground-faint, var(--text-secondary))',
  '--diffs-addition-color-override': 'var(--chat-diff-added)',
  '--diffs-deletion-color-override': 'var(--chat-diff-removed)',
  '--diffs-bg-addition-override': 'var(--diff-added-background)',
  '--diffs-bg-deletion-override': 'var(--diff-removed-background)',
  '--diffs-bg-addition-number-override': 'var(--diff-added-gutter)',
  '--diffs-bg-deletion-number-override': 'var(--diff-removed-gutter)',
}
// In scroll mode the sticky number column overlays moving code. Its surface
// must be opaque so the code cannot show through the line numbers.
const scrollStyle = {
  ...style, '--diffs-bg-context-gutter-override': 'var(--surface, light-dark(#fff, #1b1b1d))',
}
// A missing side is null, not an empty file. The worker omits rather than truncates oversized files.
const side = (name: string, contents: string | null) => contents === null ? null : { name, contents }

export default function TaskGitDiff({ file, selected, wrap }: { file: GitFileBody; selected: 'diff' | 'file'; wrap: boolean }) {
  useEffect(() => warmNativeChatDiffHighlighter(file.path), [file.path])
  const overflow = wrap ? 'wrap' : 'scroll'
  const options = useMemo(() => ({ ...diffOptions, overflow }) satisfies FileDiffOptions<undefined, undefined>, [overflow])
  const fileOptions = useMemo(() => ({ overflow, disableFileHeader: true }) satisfies FileOptions<undefined, undefined>, [overflow])
  const codeStyle = wrap ? style : scrollStyle
  const { path, before, after } = file
  const diff = useMemo(() => {
    if (!before && !after) return null
    try {
      return parseDiffFromFile(side(path, before), side(path, after), { preferredDiffLib: '@pierre/patches' })
    } catch {
      return null
    }
  }, [path, before, after])
  if (selected === 'file') {
    const which = side(path, after ?? before)
    if (!which || which.contents === '') return <p data-task-git-empty-file="">空文件</p>
    return <File file={which} options={fileOptions} style={codeStyle} />
  }
  if (!before && !after) {
    return <p data-task-git-empty-file="">{file.status === 'added' ? '新增空文件' : '删除空文件'}</p>
  }
  if (!diff) return <p className="task-git-note" role="status">无法显示逐行改动。可以切换到「查看文件」。</p>
  const count = diff.isPartial ? null : diff.hunks.reduce((totals, hunk) => ({
    added: totals.added + hunk.additionLines,
    deleted: totals.deleted + hunk.deletionLines,
  }), { added: 0, deleted: 0 })
  return <>
    {count && diff.hunks.length > 0 && <p className="task-git-change-count">此文件 · 新增 {count.added} 行 · 删除 {count.deleted} 行</p>}
    {diff.hunks.length > 0
      ? <FileDiff fileDiff={diff} options={options} style={codeStyle} />
      : <p className="task-git-note" role="status">没有可显示的逐行差异。</p>}
  </>
}
