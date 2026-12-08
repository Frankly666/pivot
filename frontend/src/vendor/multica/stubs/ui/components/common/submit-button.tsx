import { forwardRef, type ButtonHTMLAttributes } from 'react'
export const SubmitButton = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement>>(function SubmitButton(props, ref) {
  return <button ref={ref} type="submit" {...props} />
})
