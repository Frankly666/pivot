import './WorkerModel.css'
import { Check, ChevronDown, Cpu, Search, X } from 'lucide-react'
import { DropdownMenu as Menu } from 'radix-ui'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { buildModelOptions, filterSelectOptions } from '../settings/modelOptionGroups'
import { shortModelId, type ComposerModelView } from './composerModels'
import { workerModels } from './workerModelPolicy'

export interface WorkerChoice {
  current: string
  saved: string
  catalog: ComposerModelView
  busy: boolean
  unavailable: boolean
  error: string
  change: (value: string) => void
  save: (value: string) => Promise<void>
}

/** Super Agent only. Picking a model and writing a lasting preference are
 * deliberately separate actions; neither changes the main conversation model. */
export function WorkerModel({ choice, offline }: { choice: WorkerChoice; offline?: boolean }) {
  const { current, saved, catalog, busy, unavailable, change, save } = choice
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null)
  const searchRef = useRef<HTMLInputElement>(null)
  const hint = useId()
  const options = workerModels(catalog)
  const grouped = useMemo(() => buildModelOptions(options), [options])
  const showSearch = options.length >= 6
  const visible = useMemo(() => (showSearch ? filterSelectOptions(grouped, query) : grouped), [showSearch, grouped, query])
  const knownDefault = options.find(id => id === saved)
  const disabled = offline || busy
  useEffect(() => { if (disabled) setOpen(false) }, [disabled])
  useEffect(() => {
    if (!open) { setQuery(''); return }
    if (showSearch) requestAnimationFrame(() => searchRef.current?.focus({ preventScroll: true }))
  }, [open, showSearch])

  const selected = unavailable ? '不可用' : current ? shortModelId(current) : knownDefault ? shortModelId(knownDefault) : '跟随默认'
  const scope = current ? '本次' : knownDefault ? '默认' : 'Worker'
  const reason = !options.length ? catalog.notice || '目录中没有支持的执行模型。' : null
  const saveCurrent = !unavailable && current && current !== saved
  return <Menu.Root modal={false} open={open && !disabled} onOpenChange={setOpen}>
    <Menu.Trigger ref={setTrigger} type="button" className="task-model" data-worker-model-trigger="" disabled={disabled}
      aria-label={`任务执行模型，${scope}${busy ? '保存中…' : selected}`} aria-describedby={hint} title={`Worker 模型 · ${scope}：${selected}，仅用于新建任务`}>
      <Cpu aria-hidden size={15} /><span className="worker-scope">{scope}</span>
      <span className="worker-selection">{busy ? '保存中…' : selected}</span><ChevronDown aria-hidden size={13} />
    </Menu.Trigger>
    <span id={hint} className="sr-only">仅用于新建任务</span>
    <Menu.Portal>
      <Menu.Content data-worker-model-menu="" aria-label="Worker 模型" side="top" align="end"
        sideOffset={8} collisionBoundary={trigger?.closest('[data-orca-chat-panel]')} collisionPadding={10} onKeyDown={event => {
          // A portal is still a React child of the host drawer.
          if (event.key === 'Escape') event.stopPropagation()
        }}>
        <div className="wm-head">
          <Menu.Label>执行模型</Menu.Label>
          <p>仅用于本次新建任务</p>
        </div>
        {showSearch && (
          <div className="wm-search" onKeyDown={event => {
            if (event.key === 'Escape') {
              if (query) { event.preventDefault(); event.stopPropagation(); setQuery('') }
              return
            }
            if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp' && event.key !== 'Tab') event.stopPropagation()
          }}>
            <Search size={13} strokeWidth={1.8} aria-hidden="true" />
            <input ref={searchRef} type="text" value={query} placeholder="搜索模型…" aria-label="搜索模型"
              onChange={event => setQuery(event.target.value)} />
            {query && <button type="button" aria-label="清除搜索" onClick={() => { setQuery(''); searchRef.current?.focus({ preventScroll: true }) }}>
              <X size={12} strokeWidth={1.9} aria-hidden="true" />
            </button>}
          </div>
        )}
        <Menu.RadioGroup value={current} onValueChange={change}>
          {!query.trim() && (
            <Menu.RadioItem value="" data-value="">
              <span>跟随默认{knownDefault && <small>{shortModelId(knownDefault)}</small>}</span>
              <Menu.ItemIndicator><Check aria-hidden size={14} strokeWidth={2} /></Menu.ItemIndicator>
            </Menu.RadioItem>
          )}
          {visible.length === 0 ? (
            <p className="wm-empty" role="status">未找到匹配模型</p>
          ) : visible.map((item, idx) => (
            <div key={item.value}>
              {item.group && visible[idx - 1]?.group !== item.group && (
                <div className="wm-group" aria-hidden="true">{item.group}</div>
              )}
              <Menu.RadioItem value={item.value} data-value={item.value}>
                <span className="wm-item-text">
                  <span>{item.label}</span>
                  {item.hint && <small>{item.hint}</small>}
                </span>
                <Menu.ItemIndicator><Check aria-hidden size={14} strokeWidth={2} /></Menu.ItemIndicator>
              </Menu.RadioItem>
            </div>
          ))}
        </Menu.RadioGroup>
        {reason && <p role="status">{reason}</p>}
        {saved && !knownDefault && <p role="status">已存默认模型未通过当前目录验证。</p>}
        <Menu.Separator />
        {saveCurrent ? <Menu.Item onSelect={() => void save(current)}>设为后续默认</Menu.Item>
          : saved ? <Menu.Item onSelect={() => void save('')}>清除已设默认</Menu.Item>
            : <p>选定模型后，可再次打开设为后续默认。</p>}
      </Menu.Content>
    </Menu.Portal>
  </Menu.Root>
}
