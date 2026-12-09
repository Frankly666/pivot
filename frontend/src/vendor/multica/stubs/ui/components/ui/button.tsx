import { forwardRef, type ButtonHTMLAttributes } from 'react'
import { cn } from '../../lib/utils'

export const buttonVariants = (_opts?: { variant?: string; size?: string }) => ''

export const Button = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: string; size?: string
}>(function Button({ className, variant: _v, size: _s, ...props }, ref) {
  return <button ref={ref} type="button" className={cn('inline-flex items-center justify-center', className)} {...props} />
})
