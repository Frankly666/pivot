import type { ReactNode } from 'react'
export function AlertDialog({ children }: { children: ReactNode }) { return <>{children}</> }
export function AlertDialogTrigger({ children }: { children: ReactNode }) { return <>{children}</> }
export function AlertDialogContent({ children }: { children: ReactNode }) { return <div hidden>{children}</div> }
export function AlertDialogHeader({ children }: { children: ReactNode }) { return <>{children}</> }
export function AlertDialogTitle({ children }: { children: ReactNode }) { return <>{children}</> }
export function AlertDialogDescription({ children }: { children: ReactNode }) { return <>{children}</> }
export function AlertDialogFooter({ children }: { children: ReactNode }) { return <>{children}</> }
export function AlertDialogAction({ children, ...p }: { children: ReactNode; [k: string]: unknown }) { return <button type="button" {...p}>{children}</button> }
export function AlertDialogCancel({ children, ...p }: { children: ReactNode; [k: string]: unknown }) { return <button type="button" {...p}>{children}</button> }
