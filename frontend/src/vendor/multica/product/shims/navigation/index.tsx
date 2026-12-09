// @ts-nocheck
import type { ReactNode } from 'react'
export function useNavigation(){ return {} }
export function AppLink({ children, href, className }: { children?: ReactNode; href?: string; className?: string }) {
  return <a href={href || '#'} className={className}>{children}</a>
}
