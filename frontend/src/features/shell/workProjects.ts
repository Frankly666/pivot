import type { WorkItemDto } from '../../contracts/api'

/** Only repository-backed tasks belong to a project. */
export interface WorkProject {
  readonly id: string
  readonly title: string
  readonly count: number
  readonly items: readonly WorkItemDto[]
}

/** Kernel hook: best available Pivot grouping for the Multica 项目 tree. */
export function workProjects(items: readonly WorkItemDto[]): readonly WorkProject[] {
  const groups = new Map<string, WorkItemDto[]>()
  for (const item of items) {
    const key = item.repo?.trim()
    if (!key) continue
    const bucket = groups.get(key)
    if (bucket) bucket.push(item)
    else groups.set(key, [item])
  }
  return [...groups.entries()]
    .sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]))
    .map(([title, group]) => ({ id: `project:${title}`, title, count: group.length, items: group }))
}
