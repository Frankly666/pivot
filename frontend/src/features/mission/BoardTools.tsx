/* spec-lib-25-kanban · content toolbar (LAYOUT.md / STATES.md).
 * Search 220×32 + 4 labelled Lucide entries. No unlabeled icon stack, no filter pills.
 */
import { useEffect, useRef } from 'react'
import { LayoutPanelLeft, Palette, Search, Settings, StickyNote } from 'lucide-react'
import { Button } from '../../ui/primitives'

export interface BoardToolsProps {
  readonly searchQuery: string
  readonly onSearchChange: (query: string) => void
  readonly notesOpen: boolean
  readonly notesText: string
  readonly onToggleNotes: () => void
  readonly onNotesTextChange: (text: string) => void
  readonly onSendNotesToComposer: (text: string) => void
  readonly onOpenWorkbench: () => void
  readonly onOpenAppearance: () => void
  readonly onOpenSettings: () => void
}

export function BoardTools({
  searchQuery, onSearchChange, notesOpen, notesText, onToggleNotes, onNotesTextChange,
  onSendNotesToComposer, onOpenWorkbench, onOpenAppearance, onOpenSettings,
}: BoardToolsProps) {
  const searchRef = useRef<HTMLInputElement>(null)
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        if (document.querySelector('[aria-modal="true"]')) return
        event.preventDefault()
        searchRef.current?.focus()
      }
      if (event.key === 'Escape') {
        if (document.activeElement === searchRef.current) { onSearchChange(''); searchRef.current?.blur() }
        if (notesOpen) onToggleNotes()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [notesOpen, onToggleNotes, onSearchChange])

  return (
    <div className="tools" aria-label="内容区工具">
      <label className="tools__search">
        <Search size={14} aria-hidden="true" />
        <input
          ref={searchRef}
          type="search"
          value={searchQuery}
          placeholder="搜索任务或关键字…"
          aria-label="搜索任务"
          onChange={(event) => onSearchChange(event.target.value)}
        />
      </label>
      <div className="tools__spacer" />
      <div className="pop-host">
        <button type="button" className={`tool${notesOpen ? ' is-on' : ''}`} aria-expanded={notesOpen} onClick={onToggleNotes}>
          <StickyNote size={15} aria-hidden="true" /><span className="tool__word">便签</span>
        </button>
        {notesOpen ? (
          <div className="pop pop--wide" role="dialog" aria-label="随手便签">
            <div className="pop__head"><span>随手便签</span><em>内存暂存</em></div>
            <textarea className="pop__pad" value={notesText} placeholder="记下临时想法或任务要点…" onChange={(event) => onNotesTextChange(event.target.value)} />
            <div className="pop__actions">
              <Button tone="primary" disabled={!notesText.trim()} onClick={() => onSendNotesToComposer(notesText.trim())}>送入输入框</Button>
            </div>
          </div>
        ) : null}
      </div>
      <button type="button" className="tool" onClick={onOpenWorkbench}>
        <LayoutPanelLeft size={15} aria-hidden="true" /><span className="tool__word">工作台</span>
      </button>
      <button type="button" className="tool" onClick={onOpenAppearance}>
        <Palette size={15} aria-hidden="true" /><span className="tool__word">外观</span>
      </button>
      <button type="button" className="tool" onClick={onOpenSettings}>
        <Settings size={15} aria-hidden="true" /><span className="tool__word">设置</span>
      </button>
    </div>
  )
}
