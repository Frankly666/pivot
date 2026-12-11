// Verbatim port of /workspace/multica/packages/ui/components/common/file-upload-button.tsx:18-65.
// Imports are remapped to the aliases/stubs already used by the SA-44 port; the
// donor JSX, class strings, sizing contract and hidden file input are unchanged.
// The "ui" locale string comes from the donor's zh-Hans/ui.json via the port's
// existing i18n shim (useTranslation adapter in shims/i18n/index.ts).
import { useRef, type ChangeEvent } from 'react'
import { Paperclip } from '../../icons'
import { IconButton } from './icon-button'
import { cn } from '../../lib/utils'
import { useTranslation } from '../../../../product/shims/i18n'

interface FileUploadButtonProps {
  /** Called with the selected File — caller handles upload. */
  onSelect: (file: File) => void
  disabled?: boolean
  className?: string
  size?: 'sm' | 'default'
  multiple?: boolean
}

function FileUploadButton({
  onSelect,
  disabled,
  className,
  size = 'default',
  multiple = false,
}: FileUploadButtonProps) {
  const { t } = useTranslation('ui')
  const attachLabel = t(($: any) => $.attach_file)
  const inputRef = useRef<HTMLInputElement>(null)

  const handleChange = (e: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files ?? [])
    if (files.length === 0) return
    e.target.value = ''
    for (const file of files) onSelect(file)
  }

  // The default size takes the button's own icon size so it matches the
  // composer's other icon buttons (the mic). `sm` needs `size-*`, not
  // `h-* w-*`: the button's `[&_svg:not([class*='size-'])]` rule would
  // otherwise override it (icon-xs forces 12px).
  const iconSize = size === 'sm' ? 'size-3.5' : undefined
  const buttonSize = size === 'sm' ? 'icon-xs' : 'icon-sm'

  return (
    <>
      <IconButton
        type="button"
        variant="ghost"
        size={buttonSize}
        onClick={() => inputRef.current?.click()}
        disabled={disabled}
        label={attachLabel}
        className={cn('text-muted-foreground', className)}
      >
        <Paperclip className={iconSize} />
      </IconButton>
      <input
        ref={inputRef}
        type="file"
        multiple={multiple}
        className="hidden"
        onChange={handleChange}
      />
    </>
  )
}

export { FileUploadButton, type FileUploadButtonProps }
