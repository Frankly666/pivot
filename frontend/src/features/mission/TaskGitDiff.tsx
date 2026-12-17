import { File, MultiFileDiff } from '@pierre/diffs/react'
import type { FileOptions } from '@pierre/diffs'
import type { GitFileBody } from '../../contracts/gitEvidence'
import { useEffect, type CSSProperties } from 'react'
import { NATIVE_CHAT_DIFF_RENDER_OPTIONS, warmNativeChatDiffHighlighter } from '../../vendor/orca/src/renderer/src/components/native-chat/tools/diffs/native-chat-diff-worker-pool'

// Orca v1.4.310 NativeChatDiffCardBody: same stacked classic diff, wrap,
// no inner file heading and matching chat tokens. No EditProvider or actions.
const options = {
  ...NATIVE_CHAT_DIFF_RENDER_OPTIONS,
  diffStyle: 'unified', overflow: 'wrap', disableFileHeader: true, hunkSeparators: 'simple',
  diffIndicators: 'classic', parseDiffOptions: { preferredDiffLib: '@pierre/patches' },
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
const fileOptions = { overflow: 'wrap', disableFileHeader: true } as const satisfies FileOptions<undefined, undefined>

export default function TaskGitDiff({ file, selected }: { file: GitFileBody; selected: 'diff' | 'file' }) {
  useEffect(() => warmNativeChatDiffHighlighter(file.path), [file.path])
  // null means the version is genuinely absent. An empty string is a real file.
  const side = (contents: string | null) => contents === null ? null : { name: file.path, contents }
  if (selected === 'file') {
    const which = side(file.after ?? file.before)
    if (!which || which.contents === '') return <p data-task-git-empty-file="">空文件</p>
    return <File file={which} options={fileOptions} style={style} />
  }
  if (!file.before && !file.after) {
    return <p data-task-git-empty-file="">{file.status === 'added' ? '新增空文件' : '删除空文件'}</p>
  }
  const oldFile = side(file.before)
  const newFile = side(file.after)
  const shared = { options, style }
  if (oldFile && newFile) return <MultiFileDiff oldFile={oldFile} newFile={newFile} {...shared} />
  if (oldFile) return <MultiFileDiff oldFile={oldFile} newFile={null} {...shared} />
  return newFile ? <MultiFileDiff oldFile={null} newFile={newFile} {...shared} /> : null
}
