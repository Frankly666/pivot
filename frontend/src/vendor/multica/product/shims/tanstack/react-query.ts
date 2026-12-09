// @ts-nocheck
// SA-58: the donor PullRequestList reads `useQuery(issuePullRequestsOptions)`
// and expects `{ data, isLoading, isError, refetch }`. The stub queryFn runs
// synchronously (demo PR fixtures), so invoke it here like a hydrated cache.
export function useQuery(opts?: any) {
  let data: any
  try { data = typeof opts?.queryFn === 'function' ? opts.queryFn() : undefined } catch { data = undefined }
  const result = { data, isLoading: false, isError: false, error: null, refetch: async () => result }
  return result
}
export function useMutation(){ return { mutate(){}, mutateAsync: async()=>null } }
