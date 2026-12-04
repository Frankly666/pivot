/** Elapsed run time for a working task; re-renders only itself once per second. */

import { useEffect, useState } from 'react'

function mmss(ms: number): string {
  const seconds = Math.max(0, Math.floor(ms / 1000))
  return `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`
}

export function ElapsedClock({ since }: { readonly since: string }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])
  return <span data-elapsed-since={since}>{mmss(now - new Date(since).getTime())}</span>
}
