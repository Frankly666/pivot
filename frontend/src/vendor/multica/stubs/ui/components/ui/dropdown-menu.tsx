import type { ReactNode } from 'react'
export function DropdownMenu({ children }: { children: ReactNode }) { return <>{children}</> }
export function DropdownMenuTrigger({ children }: { children: ReactNode }) { return <>{children}</> }
export function DropdownMenuContent({ children }: { children: ReactNode }) { return <div hidden>{children}</div> }
export function DropdownMenuItem({ children, ...props }: { children: ReactNode; [k: string]: unknown }) { return <div {...props}>{children}</div> }
export function DropdownMenuSeparator() { return null }

// SA-57 extra stubs
export function DropdownMenuGroup(..._a: any[]) { return null as any }
export type DropdownMenuGroup = any
export function DropdownMenuLabel(..._a: any[]) { return null as any }
export type DropdownMenuLabel = any
