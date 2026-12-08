import { forwardRef, type ButtonHTMLAttributes } from 'react'
import { cn } from '../../lib/utils'
export const IconButton = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement>>(function IconButton({ className, ...props }, ref) {
  return <button ref={ref} type="button" className={cn('inline-flex size-6 items-center justify-center rounded-md', className)} {...props} />
})
