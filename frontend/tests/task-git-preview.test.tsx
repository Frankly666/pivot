import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import type { GitFileBody, GitSnapshot } from '../src/contracts/gitEvidence'
import TaskGitDiff from '../src/features/mission/TaskGitDiff'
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
      .toContain('此文件 · 新增 2 行 · 删除 1 行')
    expect(diffHtml({ ...file, status: 'added', before: null, after: 'one\ntwo' }))
      .toContain('此文件 · 新增 2 行 · 删除 0 行')
    expect(diffHtml({ ...file, status: 'deleted', before: 'one\n', after: null }))
      .toContain('此文件 · 新增 0 行 · 删除 1 行')
    expect(diffHtml({ ...file, status: 'added', before: null, after: '' })).toContain('新增空文件')
  })
})
