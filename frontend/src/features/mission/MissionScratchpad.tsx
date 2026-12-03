import { useEffect, useRef, type RefObject } from 'react'
import { Button, CloseGlyph } from '../../ui/primitives'

export function MissionScratchpad({
  text,
  onTextChange,
  onSendToComposer,
  isDrawer = false,
  onClose,
  returnFocusRef,
}: {
  readonly text: string
  readonly onTextChange: (text: string) => void
  readonly onSendToComposer: (text: string) => void
  readonly isDrawer?: boolean
  readonly onClose?: () => void
  readonly returnFocusRef?: RefObject<HTMLButtonElement | null>
}) {
  const closeRef = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!isDrawer || !onClose) return
    closeRef.current?.focus()
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { onClose(); returnFocusRef?.current?.focus() }
      if (event.key === 'Tab') {
        const items = closeRef.current?.closest('[role="dialog"]')?.querySelectorAll<HTMLElement>('button:not(:disabled), textarea')
        if (!items?.length) return
        const first = items[0]
        const last = items[items.length - 1]
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [isDrawer, onClose, returnFocusRef])

  const content = (
    <>
      <div className="mission-wing__head">
        <span id={isDrawer ? 'scratchpad-drawer-title' : undefined}>随手便签</span>
        {isDrawer ? (
          <button ref={closeRef} type="button" className="mission-scratchpad__close" aria-label="关闭便签" onClick={() => { onClose?.(); returnFocusRef?.current?.focus() }}>
            <CloseGlyph />
          </button>
        ) : <span>内存暂存</span>}
      </div>
      <textarea className="mission-scratchpad__pad" value={text} aria-label="随手便签内容" placeholder="记下临时想法或任务要点…" onChange={(event) => onTextChange(event.target.value)} />
      {text.trim() ? <div className="mission-scratchpad__foot"><Button onClick={() => onSendToComposer(text.trim())}>带入输入框</Button></div> : null}
    </>
  )
  if (!isDrawer) return <aside className="mission-wing mission-scratchpad" data-mission-scratchpad aria-label="随手便签">{content}</aside>
  return (
    <div className="mission-scratchpad-drawer" onClick={onClose}>
      <aside className="mission-wing" role="dialog" aria-modal="true" aria-labelledby="scratchpad-drawer-title" onClick={(event) => event.stopPropagation()}>{content}</aside>
    </div>
  )
}
