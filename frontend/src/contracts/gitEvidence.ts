import { z } from 'zod'

const digest = z.string().regex(/^[0-9a-f]{64}$/)
const revision = z.string().regex(/^[0-9a-f]{40}$/)
const positive = z.number().int().positive()
const entry = z.strictObject({
  id: digest,
  path: z.string().min(1).max(4096),
  status: z.enum(['added', 'modified', 'deleted']),
})
const lineCounts = z.strictObject({
  added: z.number().int().min(0).max(32768),
  deleted: z.number().int().min(0).max(32768),
})
const listingEntry = entry.extend({ line_counts: lineCounts.optional() })
const snapshot = z.strictObject({
  id: z.string().regex(/^evt_[A-Za-z0-9_-]{1,60}$/),
  sha256: digest,
  task_id: z.string().min(1),
  job_id: z.string().min(1),
  iteration: positive,
  revision: positive,
  attempt: positive,
  fence: positive,
  repo_key: z.string().min(1),
  base_sha: revision,
  head_sha: revision,
  ref_name: z.null(),
  scope: z.literal('configured_paths'),
  completed_at: z.string().refine(value => Number.isFinite(Date.parse(value))),
  omitted_paths: z.array(z.string().min(1).max(4096)).max(32),
  files: z.array(listingEntry).max(32),
}).refine(value => new Set(value.files.map(file => file.id)).size === value.files.length
  && new Set([...value.files.map(file => file.path), ...value.omitted_paths]).size === value.files.length + value.omitted_paths.length
  && value.files.length + value.omitted_paths.length <= 32)
const listing = z.strictObject({ snapshots: z.array(snapshot).max(20) })
const text = z.string().max(32768).nullable()
const fileBody = entry.extend({ before: text, after: text })

export type GitSnapshot = z.infer<typeof snapshot>
export type GitFileEntry = z.infer<typeof listingEntry>
export type GitFileBody = z.infer<typeof fileBody>

export function readGitListing(data: unknown, taskId: string, repoKey: string): GitSnapshot[] {
  const rows = listing.parse(data).snapshots
  if (rows.some(row => row.task_id !== taskId || row.repo_key !== repoKey)
    || new Set(rows.map(row => row.id)).size !== rows.length) throw Error('Unexpected Git evidence binding')
  return rows
}

export function readGitFile(data: unknown, expected: GitFileEntry): GitFileBody {
  const file = fileBody.parse(data)
  if (file.id !== expected.id || file.path !== expected.path || file.status !== expected.status
    || (file.status === 'added' ? file.before !== null || file.after === null
      : file.status === 'deleted' ? file.before === null || file.after !== null
      : file.before === null || file.after === null || file.before === file.after)) {
    throw Error('Unexpected Git file binding')
  }
  if ([file.before, file.after].some(value => value !== null && new TextEncoder().encode(value).byteLength > 32768)) {
    throw Error('Git file too large')
  }
  return file
}
