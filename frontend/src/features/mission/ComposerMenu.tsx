/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__ComposerMenu.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:201 (data-act="open-pop")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import type { WorkItemDto } from '../../contracts/api'
import { SearchGlyph } from '../../ui/primitives'

export function ComposerMenu({ tasks, onAttach, onTarget }: {
  readonly tasks: readonly WorkItemDto[]
  readonly onAttach: () => void
  readonly onTarget: (item: WorkItemDto) => void
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const root = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const visible = tasks.filter((item) => `${item.id} ${item.goal}`.toLowerCase().includes(query.toLowerCase())).slice(0, 12)
  useEffect(() => { if (open) input.current?.focus() }, [open])
  useEffect(() => {
    if (!open) return
    const close = (event: MouseEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false) }
    const escape = (event: globalThis.KeyboardEvent) => {
      if (event.key !== 'Escape' || !root.current?.contains(event.target as Node)) return
      event.preventDefault()
      event.stopPropagation()
      setOpen(false)
      trigger.current?.closest('form')?.querySelector('textarea')?.focus()
    }
    document.addEventListener('click', close)
    document.addEventListener('keydown', escape, true)
    return () => {
      document.removeEventListener('click', close)
      document.removeEventListener('keydown', escape, true)
    }
  }, [open])
  const keyDown = (event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      setOpen(false)
      trigger.current?.closest('form')?.querySelector('textarea')?.focus()
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      const items = Array.from(root.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? [])
      const index = items.indexOf(document.activeElement as HTMLButtonElement)
      const next = items[(index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % Math.max(1, items.length)]
      next?.focus()
    }
  }
  return (
    <div ref={root} className="mission-composer__add" onKeyDown={keyDown}>
      <button ref={trigger} type="button" className="pivot-btn mission-composer__add-btn" aria-label="添加资料或引用任务" aria-expanded={open} onClick={() => setOpen((value) => !value)}>+</button>
      {open ? (
        <div className="mission-composer__menu" role="menu">
          <button type="button" role="menuitem" onClick={() => { onAttach(); setOpen(false) }}>添加资料</button>
          <label className="mission-composer__menu-search"><span className="mission-composer__search-icon"><SearchGlyph /></span><input ref={input} aria-label="引用任务搜索" placeholder="引用真实任务…" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
          {visible.map((item) => <button type="button" role="menuitem" key={item.id} onClick={() => { onTarget(item); setOpen(false); setQuery('') }}>接续 #{item.id}<span>{item.goal}</span></button>)}
          {!visible.length ? <p>没有匹配的当前任务</p> : null}
        </div>
      ) : null}
    </div>
  )
}
