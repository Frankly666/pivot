import { useCallback, useEffect, useState } from 'react'
import { onCapabilitiesRefresh } from '../../lib/marketplaceEvents'
import type { KernelTransport } from '../../lib/transport'

interface CatalogResult<T> {
  api: KernelTransport
  revision: number
  data?: T
  failure?: { cause: unknown }
}

/** Keep the previous response visible during refresh, scoped to the current transport. */
export function useCatalog<T>(api: KernelTransport, revision: number,
  read: (api: KernelTransport, signal: AbortSignal, force: boolean) => Promise<T>) {
  const [result, setResult] = useState<CatalogResult<T>>()
  useEffect(() => {
    const request = new AbortController()
    function fail(cause: unknown) {
      setResult(last => ({ api, revision, data: last?.api === api ? last.data : undefined, failure: { cause } }))
    }
    const timeout = window.setTimeout(() => {
      request.abort()
      fail(new Error('读取超时，请重新刷新。'))
    }, 15_000)
    async function load() {
      try {
        const data = await read(api, request.signal, revision > 0)
        if (!request.signal.aborted) setResult({ api, revision, data })
      } catch (cause) {
        if (!request.signal.aborted) fail(cause)
      } finally {
        window.clearTimeout(timeout)
      }
    }
    void load()
    return () => { window.clearTimeout(timeout); request.abort() }
  }, [api, revision, read])
  const current = result?.api === api ? result : undefined
  const pending = current?.revision !== revision
  return { data: current?.data, pending, failure: pending ? undefined : current?.failure }
}

async function readMarketplace(api: KernelTransport, signal: AbortSignal, force: boolean) {
  const snapshot = await api.fetchMarketplace(force, signal)
  if (!Array.isArray(snapshot?.items) || !Array.isArray(snapshot.sources) || !Array.isArray(snapshot.custom_installed)) {
    throw new Error('商城目录响应无效，请重新读取。')
  }
  return snapshot
}

export function useMarketplace(api: KernelTransport) {
  const [revision, setRevision] = useState(0)
  const refresh = useCallback(() => setRevision(n => n + 1), [])
  useEffect(() => onCapabilitiesRefresh(refresh), [refresh])
  const { data: snapshot, pending, failure } = useCatalog(api, revision, readMarketplace)
  return { snapshot, pending, failure, revision, refresh }
}

export function errorText(cause: unknown, fallback: string) {
  return cause instanceof Error && cause.message ? cause.message : fallback
}
