export type GitLineCounts = { added: number; deleted: number }

export function TaskGitCounts({ counts }: { counts: GitLineCounts }) {
  return <span className="task-git-counts" role="group" aria-label={`新增 ${counts.added} 行，删除 ${counts.deleted} 行`}>
    <span aria-hidden="true" data-count="added">+{counts.added}</span>
    <span aria-hidden="true" data-count="deleted">−{counts.deleted}</span>
  </span>
}
