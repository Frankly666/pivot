import { describe, expect, it } from 'vitest'
import { readGitFile, readGitListing } from '../src/contracts/gitEvidence'

const file = { id: 'a'.repeat(64), path: 'nested/style.css', status: 'modified' as const }
const row = {
  id: 'evt_done', sha256: 'b'.repeat(64), task_id: 'tsk_source', job_id: 'job_source',
  iteration: 3, revision: 4, attempt: 2, fence: 5, repo_key: 'project',
  base_sha: 'c'.repeat(40), head_sha: 'c'.repeat(40), ref_name: null, scope: 'configured_paths',
  completed_at: '2026-12-15T10:00:00Z', omitted_paths: ['not-text.bin'], files: [file],
}
describe('accepted Git evidence on a task card', () => {
  it('only accepts the current task/project, strict manifest DTO, and unique file identities', () => {
    expect(readGitListing({ snapshots: [row] }, row.task_id, row.repo_key)).toEqual([row])
    expect(() => readGitListing({ snapshots: [row] }, 'tsk_other', row.repo_key)).toThrow()
    expect(() => readGitListing({ snapshots: [row] }, row.task_id, 'other')).toThrow()
    expect(() => readGitListing({ snapshots: [row, row] }, row.task_id, row.repo_key)).toThrow()
    expect(() => readGitListing({ snapshots: [{ ...row, files: [file, file] }] }, row.task_id, row.repo_key)).toThrow()
    expect(() => readGitListing({ snapshots: [{ ...row, files: [{ ...file, after: 'source' }] }] }, row.task_id, row.repo_key)).toThrow()
    expect(readGitListing({ snapshots: [{ ...row, files: [] }] }, row.task_id, row.repo_key)[0]?.files).toEqual([])
    expect(readGitListing({ snapshots: [] }, row.task_id, row.repo_key)).toEqual([])
  })
  it('retains CRLF and differentiates missing sides from an empty file', () => {
    expect(readGitFile({ ...file, before: 'before\r\n', after: 'after\r\n' }, file).after).toBe('after\r\n')
    const added = { ...file, status: 'added' as const }
    const deleted = { ...file, status: 'deleted' as const }
    expect(readGitFile({ ...added, before: null, after: '' }, added)).toMatchObject({ before: null, after: '' })
    expect(readGitFile({ ...deleted, before: '', after: null }, deleted)).toMatchObject({ before: '', after: null })
    expect(() => readGitFile({ ...added, before: '', after: '' }, added)).toThrow()
    expect(() => readGitFile({ ...file, before: '', after: null }, file)).toThrow()
    expect(() => readGitFile({ ...file, path: 'other.css', before: 'one', after: 'two' }, file)).toThrow()
    expect(() => readGitFile({ ...file, before: '', after: '中文'.repeat(20000) }, file)).toThrow()
  })
  it('accepts safe optional list counts without changing the strict single-file body', () => {
    const counts = { added: 2, deleted: 1 }
    const counted = { ...file, line_counts: counts }
    expect(readGitListing({ snapshots: [{ ...row, files: [counted] }] }, row.task_id, row.repo_key)[0]?.files[0])
      .toEqual(counted)
    for (const added of [-1, 0.5, 32769]) {
      expect(() => readGitListing({ snapshots: [{ ...row, files: [{ ...counted, line_counts: { ...counts, added } }] }] },
        row.task_id, row.repo_key)).toThrow()
    }
    expect(() => readGitFile({ ...counted, before: 'one\n', after: 'two\n' }, counted)).toThrow()
    expect(readGitFile({ ...file, before: 'one\n', after: 'two\n' }, counted).id).toBe(file.id)
  })
})
