export interface MagpieMarkProps {
  size?: number
  className?: string
  strokeWidth?: number
}

/** Distinct geometric gateway/router mark for Magpie (twin rails + diagonal switch bridge). */
export function MagpieMark({ size = 16, className, strokeWidth = 1.75 }: MagpieMarkProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <rect x="3.5" y="3.5" width="17" height="17" rx="5" stroke="currentColor" strokeWidth={strokeWidth} />
      <circle cx="8.5" cy="9" r="1.5" fill="currentColor" />
      <circle cx="15.5" cy="15" r="1.5" fill="currentColor" />
      <path d="M9.8 9.8L14.2 14.2" stroke="currentColor" strokeWidth={strokeWidth} strokeLinecap="round" />
      <path d="M12.5 9H15.5V12" stroke="currentColor" strokeWidth={strokeWidth} strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

export default MagpieMark
