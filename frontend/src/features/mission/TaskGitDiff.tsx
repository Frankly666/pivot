import { File, FileDiff, type FileDiffOptions } from '@pierre/diffs/react'
import { parseDiffFromFile, type FileDiffMetadata, type FileOptions, type Hunk } from '@pierre/diffs'
import { ChevronDown } from 'lucide-react'
import type { GitFileBody } from '../../contracts/gitEvidence'
import { useEffect, useMemo, useState, type CSSProperties } from 'react'
import { NATIVE_CHAT_DIFF_RENDER_OPTIONS, warmNativeChatDiffHighlighter } from '../../vendor/orca/src/renderer/src/components/native-chat/tools/diffs/native-chat-diff-worker-pool'
import { TaskGitCounts, type GitLineCounts } from './TaskGitCounts'
import './taskGitEvidence.css'

// Orca v1.4.310 NativeChatDiffCardBody: same stacked classic diff,
// no inner file heading and matching chat tokens. No EditProvider or actions.
// Only the sticky column, not the lines behind it, needs an opaque surface.
const scrollGutterCSS = '[data-overflow=scroll] [data-gutter]{background-color:var(--surface,light-dark(#fff,#1b1b1d))}'
const diffOptions = {
  ...NATIVE_CHAT_DIFF_RENDER_OPTIONS,
  diffStyle: 'unified', disableFileHeader: true, hunkSeparators: 'simple',
  diffIndicators: 'classic',
  unsafeCSS: '[data-line],[data-no-newline],[data-gutter-buffer],[data-column-number]{--mix-light:0%;--mix-dark:0%}' + scrollGutterCSS,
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
// A missing side is null, not an empty file. The worker omits rather than truncates oversized files.
const side = (name: string, contents: string | null) => contents === null ? null : { name, contents }

// Project one already-parsed hunk. Only internal array indices are rebased;
// the renderer still gets the original old/new line numbers and exact text.
export function projectGitHunk(diff: FileDiffMetadata, hunk: Hunk): FileDiffMetadata {
  const additionLines = diff.additionLines.slice(hunk.additionLineIndex, hunk.additionLineIndex + hunk.additionCount)
  const deletionLines = diff.deletionLines.slice(hunk.deletionLineIndex, hunk.deletionLineIndex + hunk.deletionCount)
  const length = (lines: string[]) => lines.reduce((sum, line) => sum + line.length, 0)
  return {
    ...diff, cacheKey: undefined, isPartial: true, additionLines, deletionLines,
    additionCharacterCount: length(additionLines), deletionCharacterCount: length(deletionLines),
    splitLineCount: hunk.splitLineCount, unifiedLineCount: hunk.unifiedLineCount,
    hunks: [{
      ...hunk, collapsedBefore: 0, unifiedLineStart: 0, splitLineStart: 0, additionLineIndex: 0, deletionLineIndex: 0,
      hunkContent: hunk.hunkContent.map(block => ({
        ...block, additionLineIndex: block.additionLineIndex - hunk.additionLineIndex,
        deletionLineIndex: block.deletionLineIndex - hunk.deletionLineIndex,
      })),
    }],
  }
}

function HunkBody({ diff, hunk, options }: {
  diff: FileDiffMetadata; hunk: Hunk; options: FileDiffOptions<undefined, undefined>
}) {
  const view = useMemo(() => projectGitHunk(diff, hunk), [diff, hunk])
  return <FileDiff fileDiff={view} options={options} style={style} />
}

function HunkSection({ diff, hunk, initial, options }: {
  diff: FileDiffMetadata; hunk: Hunk; initial: boolean; options: FileDiffOptions<undefined, undefined>
}) {
  const [open, setOpen] = useState(initial)
  const start = hunk.additionCount ? hunk.additionStart : hunk.deletionStart
  const size = hunk.additionCount || hunk.deletionCount
  const range = size > 1 ? `${start}–${start + size - 1}` : String(start)
  return <details className="task-git-hunk" open={open} data-hunk-range={range} onToggle={event => setOpen(event.currentTarget.open)}>
    <summary><ChevronDown size={16} aria-hidden /><span>第 {range} 行</span>
      {!diff.isPartial && <TaskGitCounts counts={{ added: hunk.additionLines, deleted: hunk.deletionLines }} />}
    </summary>
    {open && <HunkBody diff={diff} hunk={hunk} options={options} />}
  </details>
}

export default function TaskGitDiff({ file, selected, wrap, onCounts }: {
  file: GitFileBody; selected: 'diff' | 'file'; wrap: boolean; onCounts?: (counts: GitLineCounts | null) => void
}) {
  useEffect(() => warmNativeChatDiffHighlighter(file.path), [file.path])
  const overflow = wrap ? 'wrap' : 'scroll'
  const options = useMemo(() => ({ ...diffOptions, overflow }) satisfies FileDiffOptions<undefined, undefined>, [overflow])
  const fileOptions = useMemo<FileOptions<undefined, undefined>>(
    () => ({ overflow, disableFileHeader: true, unsafeCSS: scrollGutterCSS }), [overflow],
  )
  const { path, before, after } = file
  const emptyChange = !before && !after
  const diff = useMemo(() => {
    if (!before && !after) return null
    try {
      return parseDiffFromFile(side(path, before), side(path, after), { preferredDiffLib: '@pierre/patches' })
    } catch {
      return null
    }
  }, [path, before, after])
  const counts = useMemo(() => emptyChange ? { added: 0, deleted: 0 }
    : diff && !diff.isPartial ? diff.hunks.reduce((totals, hunk) => ({
      added: totals.added + hunk.additionLines, deleted: totals.deleted + hunk.deletionLines,
    }), { added: 0, deleted: 0 }) : null, [diff, emptyChange])
  useEffect(() => onCounts?.(counts), [counts, onCounts])
  if (selected === 'file') {
    const which = side(path, after ?? before)
    if (!which || which.contents === '') return <p className="task-git-status" data-task-git-empty-file="">空文件</p>
    return <File file={which} options={fileOptions} style={style} />
  }
  if (emptyChange) {
    return <p className="task-git-status" data-task-git-empty-file="">{file.status === 'added' ? '新增空文件' : '删除空文件'}</p>
  }
  if (!diff) return <p className="task-git-note" role="status">无法显示逐行改动。可以切换到「查看文件」。</p>
  if (!diff.hunks.length) return <p className="task-git-note" role="status">没有可显示的逐行差异。</p>
  return <div className="task-git-hunks">
    {diff.hunks.map((hunk, index) => <HunkSection key={index} hunk={hunk} diff={diff} initial={index === 0} options={options} />)}
  </div>
}
