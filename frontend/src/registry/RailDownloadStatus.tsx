import { useEffect, useState, type RefObject } from 'react'

type UpdatePhase = 'submitting' | 'download' | 'verify' | 'drain' | 'restart' | 'validate'
  | 'installed' | 'rolled_back' | 'failed' | 'uncertain'

/** Optional read projection for a controller that has already authorized the current
 * install and operation. The controller retains its durable revision across reconnects
 * and clears the projection on lost authority. A future controller maps its
 * downloading/received_bytes fields to download/downloaded_bytes here; this
 * view is not a wire schema and never requests or starts an update. */
export interface CurrentUpdateRailProjection {
  readonly operationId: string
  readonly revision: number
  readonly snapshot: {
    readonly operation_id: string
    readonly revision: number
    readonly phase: UpdatePhase
    readonly downloaded_bytes: number | null
    /** null unless the archive total was verified against the signed release. */
    readonly signed_total_bytes: number | null
  } | null
}

function nonnegative(value: number | null): value is number {
  return value !== null && Number.isSafeInteger(value) && value >= 0
}

export function currentRailDownload(projection?: CurrentUpdateRailProjection | null) {
  if (typeof projection?.operationId !== 'string' || !projection.operationId.trim() || !nonnegative(projection.revision)) return null
  const current = projection.snapshot
  if (!current || current.operation_id !== projection.operationId ||
      current.revision !== projection.revision || current.phase !== 'download') return null
  const bytes = current.downloaded_bytes
  const total = current.signed_total_bytes
  const ratio = nonnegative(bytes) && nonnegative(total) && total > 0 && bytes <= total ? bytes / total : null
  return { operationId: projection.operationId, ratio }
}

export function RailDownloadStatus({ ratio, upper, footer }: {
  ratio: number | null
  upper: RefObject<HTMLUListElement | null>
  footer: RefObject<HTMLDivElement | null>
}) {
  const [hasRoom, setHasRoom] = useState(false)
  useEffect(() => {
    const start = upper.current
    const end = footer.current
    const rail = end?.closest('.mc-rail')
    if (!start || !end || !rail) return
    const measure = () => {
      const gap = end.getBoundingClientRect().top - start.getBoundingClientRect().bottom
      setHasRoom(gap >= 36 && rail.clientWidth >= 54 && rail.scrollHeight <= rail.clientHeight + 1)
    }
    const observer = new ResizeObserver(measure)
    observer.observe(start)
    observer.observe(end)
    observer.observe(rail)
    measure()
    return () => observer.disconnect()
  }, [upper, footer])
  if (!hasRoom) return null
  const percent = ratio === null ? undefined : ratio === 1 ? 100 : Math.min(99, Math.floor(ratio * 100 + 1e-12))
  return <span className="mc-rail-download" role="progressbar" aria-label="下载中"
    aria-valuenow={percent}>
    {ratio !== null && ratio > 0 && <span aria-hidden="true" className="mc-rail-download__fill"
      data-complete={ratio === 1 || undefined} style={{ width: (ratio * 100) + '%' }}>
      <svg viewBox="0 0 2 23" preserveAspectRatio="none" focusable="false">
        <path d="M0 -2H1.25C.6 3.5 2 9 2 13C2 18 .8 20 1.3 25H0Z" />
      </svg>
    </span>}
    <span className="mc-rail-download__caption">下载中</span>
  </span>
}
