// @ts-nocheck
/* Verbatim port of /workspace/multica/packages/views/issues/hooks/use-new-comments-while-away.ts
 * (issue-detail.tsx:2062-2066 wires it to `jumpToLatest.away`). F4: the
 * "跳到最新" dock's count and label come from this arrival list, not from a
 * hardcoded `count={0}`. Pivot's feed entries play the role of donor
 * TimelineEntry; deleted-comment filtering is a no-op here (no deletions). */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

export function useNewCommentsWhileAway(
  timeline: readonly { readonly type: string; readonly id: string; readonly actor_type?: string; readonly actor_id?: string; readonly created_at?: string }[],
  { ready, away, userId, resetKey }: { ready: boolean; away: boolean; userId: string | undefined; resetKey: string },
): { ids: readonly string[]; clear: () => void } {
  const [ids, setIds] = useState<string[]>([])
  const seenRef = useRef<Set<string> | null>(null)
  const newestRef = useRef(Number.NEGATIVE_INFINITY)
  const keyRef = useRef(resetKey)
  const awayRef = useRef(away)
  awayRef.current = away

  useEffect(() => {
    if (keyRef.current !== resetKey) {
      keyRef.current = resetKey
      seenRef.current = null
      newestRef.current = Number.NEGATIVE_INFINITY
      setIds((prev) => (prev.length === 0 ? prev : []))
    }
    if (!ready) return
    const comments = timeline.filter((entry) => entry.type === 'comment')
    if (seenRef.current === null) {
      seenRef.current = new Set(comments.map((entry) => entry.id))
      newestRef.current = comments.reduce((newest, entry) => {
        const at = createdAt(entry)
        return at > newest ? at : newest
      }, Number.NEGATIVE_INFINITY)
      return
    }
    const seen = seenRef.current
    const since = newestRef.current
    const arrived: string[] = []
    for (const entry of comments) {
      if (seen.has(entry.id)) continue
      seen.add(entry.id)
      const at = createdAt(entry)
      if (!(at > since)) continue
      if (at > newestRef.current) newestRef.current = at
      if (!awayRef.current) continue
      if (entry.actor_type === 'member' && entry.actor_id === userId) continue
      arrived.push(entry.id)
    }
    if (arrived.length > 0) setIds((prev) => [...prev, ...arrived])
  }, [timeline, ready, resetKey, userId])

  useEffect(() => {
    if (!away) setIds((prev) => (prev.length === 0 ? prev : []))
  }, [away])

  const clear = useCallback(() => setIds((prev) => (prev.length === 0 ? prev : [])), [])

  const live = useMemo(() => {
    if (ids.length === 0) return ids
    const present = new Set(timeline.filter((entry) => entry.type === 'comment').map((entry) => entry.id))
    return ids.filter((id) => present.has(id))
  }, [ids, timeline])

  return { ids: live, clear }
}

function createdAt(entry: { readonly created_at?: string }) {
  return Date.parse(entry.created_at ?? '')
}
