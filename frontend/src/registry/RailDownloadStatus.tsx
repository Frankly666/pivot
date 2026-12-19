import { Download } from 'lucide-react'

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

/** Occupy the update button's slot without changing the order of the other tools. */
export function RailDownloadStatus({ ratio }: { ratio: number | null }) {
  const percent = ratio === null ? undefined : ratio === 1 ? 100 : Math.min(99, Math.floor(ratio * 100 + 1e-12))
  return <span className="mc-rail-download" role="progressbar" aria-label="下载中"
    title={percent === undefined ? '下载中' : '下载中 · ' + percent + '%'} aria-valuenow={percent}>
    {percent === undefined ? <Download aria-hidden size={15} strokeWidth={1.75} /> : <>
      <span>{percent}%</span>
      <span className="mc-rail-download__track" aria-hidden><span style={{ width: percent + '%' }} /></span>
    </>}
  </span>
}
