import { describe, expect, it } from 'vitest'
import { currentRailDownload, type CurrentUpdateRailProjection } from '../src/registry/RailDownloadStatus'

const base = {
  operationId: 'active-download',
  revision: 7,
  snapshot: {
    operation_id: 'active-download', phase: 'download', revision: 7, downloaded_bytes: 13, signed_total_bytes: 100,
  },
} satisfies CurrentUpdateRailProjection
function update(fields: Partial<NonNullable<CurrentUpdateRailProjection['snapshot']>>) {
  return { ...base, snapshot: { ...base.snapshot, ...fields } }
}

describe('narrow rail read-only download status', () => {
  it('requires the projected revision of the current authorized operation', () => {
    expect(currentRailDownload()).toBeNull()
    expect(currentRailDownload({ ...base, snapshot: null })).toBeNull()
    expect(currentRailDownload({ ...base, revision: NaN })).toBeNull()
    expect(currentRailDownload({ ...base, operationId: ' ' })).toBeNull()
    expect(currentRailDownload(update({ operation_id: 'stale-attempt' }))).toBeNull()
    expect(currentRailDownload(update({ revision: 6 }))).toBeNull()
    expect(currentRailDownload(update({ revision: 8 }))).toBeNull()
    expect(currentRailDownload(update({ phase: 'verify' }))).toBeNull()
    expect(currentRailDownload(update({ phase: 'installed' }))).toBeNull()
    expect(currentRailDownload(base)).toEqual({ operationId: 'active-download', ratio: .13 })
  })
  it.each([0, 13, 48, 92, 100])('binds fill to confirmed bytes (%d/100)', downloaded_bytes => {
    expect(currentRailDownload(update({ downloaded_bytes }))?.ratio).toBe(downloaded_bytes / 100)
  })
  it.each([null, 0, -1, 1.5, Infinity, Number.MAX_SAFE_INTEGER + 1])('never guesses an unverified total (%s)', signed_total_bytes => {
    expect(currentRailDownload(update({ signed_total_bytes }))?.ratio).toBeNull()
  })
  it.each([null, -1, 1.5, NaN, 101, 130, Number.MAX_SAFE_INTEGER + 1])('uses no fill for missing or invalid bytes (%s)', downloaded_bytes => {
    expect(currentRailDownload(update({ downloaded_bytes }))?.ratio).toBeNull()
  })
})
