export function issuePullRequestSummariesOptions(_args: unknown) { return { queryKey: ['pr-stub'], queryFn: async () => [] } }
export function derivePullRequestVerdict(_pr: unknown) { return { kind: 'passing' as const } }
