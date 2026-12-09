// @ts-nocheck
import { useRef } from 'react'
export function useSingleRowFit({ count }: { count: number; gap?: number; reserve?: number; reserveOnOverflow?: boolean }) {
  return { containerRef: useRef(null), measureRef: useRef(null), fitCount: count }
}
