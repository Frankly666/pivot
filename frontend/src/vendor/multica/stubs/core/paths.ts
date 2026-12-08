export function useWorkspacePaths() {
  return { issueDetail: (id: string) => `#issue/${id}` }
}
export function useCurrentWorkspace() { return { id: 'pivot', name: 'Pivot' } }
