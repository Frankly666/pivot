import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import { parseDiffFromFile } from '@pierre/diffs'
import type { GitFileBody, GitSnapshot } from '../src/contracts/gitEvidence'
import TaskGitDiff, { projectGitHunk } from '../src/features/mission/TaskGitDiff'
import { TaskGitFiles, TaskGitPreview } from '../src/features/mission/TaskGitEvidence'

// SSR has no Web Worker global. Keep the real pinned parser and renderer in this test.
vi.mock('../src/vendor/orca/src/renderer/src/components/native-chat/tools/diffs/native-chat-diff-worker-pool', () => ({
  NATIVE_CHAT_DIFF_RENDER_OPTIONS: {},
  warmNativeChatDiffHighlighter: () => undefined,
}))

const file = { id: 'a'.repeat(64), path: 'examples/a-change.ts', status: 'modified' as const }
const snapshot = {
  id: 'evt_done', sha256: 'b'.repeat(64), task_id: 'tsk_source', job_id: 'job_source', iteration: 3,
  revision: 4, attempt: 2, fence: 5, repo_key: 'project', base_sha: 'c'.repeat(40), head_sha: 'c'.repeat(40),
  ref_name: null, scope: 'configured_paths', completed_at: '2026-12-15T10:00:00Z', omitted_paths: [], files: [file],
} satisfies GitSnapshot
const noop = () => undefined
const diffHtml = (source: GitFileBody) => renderToStaticMarkup(<TaskGitDiff file={source} selected="diff" wrap />)

describe('read-only Git evidence presentation', () => {
  it('only labels complete accepted path results as unchanged, and no result stays hidden', () => {
    const listHtml = (rows: GitSnapshot[]) => renderToStaticMarkup(<TaskGitFiles rows={rows} onOpen={noop} />)
    expect(listHtml([])).toBe('')
    expect(listHtml([{ ...snapshot, files: [] }])).toContain('已核路径无改动')
    const omitted = listHtml([{ ...snapshot, files: [], omitted_paths: ['missing.txt'] }])
    expect(omitted).toContain('1 个路径未收录')
    expect(omitted).not.toContain('已核路径无改动')
    expect(omitted).not.toContain('missing.txt')
  })

  it('uses the owner listing count without claiming unavailable change totals', () => {
    const html = renderToStaticMarkup(<TaskGitFiles rows={[snapshot]} onOpen={noop} />)
    expect(html).toContain('1 个文件有改动')
    expect(html).toContain('examples/a-change.ts')
    expect(html).not.toContain('data-count=')
    expect(html).toContain('未统计')
    const preview = { snapshot, file, close: noop, retry: noop, onOpenFile: noop }
    expect(renderToStaticMarkup(<TaskGitPreview {...preview} />)).not.toContain('查看已核文件列表')
    const other = { ...file, id: 'd'.repeat(64), path: 'examples/another.ts' }
    expect(renderToStaticMarkup(<TaskGitPreview {...preview} snapshot={{ ...snapshot, files: [file, other] }} />))
      .toContain('aria-label="查看已核文件列表" aria-expanded="false"')
  })

  it('renders known rows and leaves out totals when any row or path is missing', () => {
    const first = { ...file, line_counts: { added: 2, deleted: 1 } }
    const second = { ...file, id: 'f'.repeat(64), path: 'examples/other.ts', line_counts: { added: 1, deleted: 3 } }
    const list = (row: GitSnapshot) => renderToStaticMarkup(<TaskGitFiles rows={[row]} onOpen={noop} />)
    const full = { ...snapshot, files: [first, second] }
    const html = list(full)
    expect(html).toContain('aria-label="新增 3 行，删除 4 行"')
    expect(html).toContain('examples/a-change.ts · 修改 · 新增 2 行，删除 1 行')
    expect(list({ ...full, omitted_paths: ['excluded.txt'] })).not.toContain('aria-label="新增 3 行，删除 4 行"')
    expect(list({ ...full, files: [first, file] })).not.toContain('aria-label="新增 3 行，删除 4 行"')
  })

  it('has a readable path, close, and distinct loading and retry controls', () => {
    const preview = { snapshot, file, close: noop, retry: noop }
    const loading = renderToStaticMarkup(<TaskGitPreview {...preview} />)
    expect(loading).toContain('examples/a-change.ts')
    expect(loading).toContain('aria-label="关闭改动预览"')
    expect(loading).toContain('role="status">正在读取本次改动')
    const failed = renderToStaticMarkup(<TaskGitPreview {...preview} failed />)
    expect(failed).toContain('role="alert">读取文件失败')
    expect(failed).toContain('重试')
    expect(failed).not.toContain('查看文件')
  })

  it('uses parsed change counts without context and distinguishes an absent side from an empty file', () => {
    expect(diffHtml({ ...file, before: 'same\nold\nend\n', after: 'same\nnext\nlast\nend\n' }))
      .toContain('aria-label="新增 2 行，删除 1 行"')
    expect(diffHtml({ ...file, status: 'added', before: null, after: 'one\ntwo' }))
      .toContain('aria-label="新增 2 行，删除 0 行"')
    expect(diffHtml({ ...file, status: 'deleted', before: 'one\n', after: null }))
      .toContain('aria-label="新增 0 行，删除 1 行"')
    expect(diffHtml({ ...file, status: 'added', before: null, after: '' })).toContain('新增空文件')
  })

  it('slices a later parsed hunk without changing absolute old or new line numbers', () => {
    const before = Array.from({ length: 70 }, (_, index) => `// fixture line ${index + 1}\n`)
    const after = [...before]
    after[2] = 'const earlier = 1;\n'
    after.splice(50, 1)
    const parsed = parseDiffFromFile({ name: file.path, contents: before.join('') },
      { name: file.path, contents: after.join('') }, { preferredDiffLib: '@pierre/patches' })
    expect(parsed.hunks).toHaveLength(2)
    const hunk = parsed.hunks[1]!
    const view = projectGitHunk(parsed, hunk)
    expect(view.hunks[0]).toMatchObject({
      additionStart: hunk.additionStart, deletionStart: hunk.deletionStart, additionLines: 0, deletionLines: 1,
      additionLineIndex: 0, deletionLineIndex: 0, unifiedLineStart: 0, collapsedBefore: 0,
    })
    expect(view.deletionLines).toContain('// fixture line 51\n')
    expect(view.additionLines).not.toContain('// fixture line 51\n')
    expect(view.additionLines).not.toContain('const earlier = 1;\n')
  })
})
