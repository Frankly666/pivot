import { toggleDraft } from '../../ui/usePopupMotion'
import { memo, useId, useRef, useState } from 'react'
import { ArrowUpRight, CircleDashed, Ellipsis, Inbox, Laptop, Pencil, Plus, Trash2 } from 'lucide-react'
import type { BoardTodo, BoardTodos } from './useBoardTodos'
import { isPlainEnterSubmit } from './keyboardIntent'
import { pushUndoToast } from '../../ui/CraftToast'
import { clearActiveShatter, triggerCardShatter } from './CardExitPhysics'

function localDate(stamp: number) {
  const day = new Date(stamp)
  const today = new Date()
  if (today.toDateString() === day.toDateString()) return '今天'
  today.setDate(today.getDate() - 1)
  return today.toDateString() === day.toDateString() ? '昨天' : day.toLocaleDateString('zh-CN')
}

export const TodoColumnBody = memo(function TodoColumnBody({ desktop, todos, project, searching, onOpenTask, taskIds }: {
  desktop?: boolean
  todos: BoardTodos
  project: string | null
  searching: boolean
  taskIds: ReadonlySet<string>
  onOpenTask: (taskId: string) => void
}) {
  const editorId = useId()
  const inputId = `${editorId}-input`
  const hintId = `${editorId}-hint`
  const add = useRef<HTMLButtonElement>(null)
  const trigger = useRef<HTMLElement | null>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const composing = useRef(false)
  const [edit, setEdit] = useState<{ original?: BoardTodo; text: string }>()
  const [removing, setRemoving] = useState<BoardTodo>()
  const [restoredText, setRestoredText] = useState<string | null>(null)
  const [notice, setNotice] = useState('')

  function begin(button: HTMLButtonElement, original?: BoardTodo) {
    // Disabling the menu command can suppress blur. Close explicitly and
    // restore focus to the still-visible disclosure, not its hidden button.
    const menu = button.closest<HTMLDetailsElement>('.draft-actions')
    trigger.current = menu?.querySelector('summary') ?? button
    if (menu) menu.open = false
    setRemoving(undefined)
    setNotice('')
    // Freeze the revision when editing starts, not when saving after another tab has written.
    setEdit({ original, text: original?.text ?? '' })
    requestAnimationFrame(() => input.current?.focus())
  }
  function close() {
    setEdit(undefined)
    setRemoving(undefined)
    requestAnimationFrame(() => (trigger.current?.isConnected ? trigger.current : add.current)?.focus())
  }
  function save() {
    if (!edit?.text.trim() || !todos.ready) return
    const { original, text } = edit
    if (original ? todos.update(original.id, text, original.revision) : todos.create(text)) {
      setNotice(original ? '待办已更新。' : '待办已保存，尚未发送。')
      close()
    }
  }

  function row(item: BoardTodo) {
    const linked = item.status === 'linked'
    const confirm = removing?.id === item.id
    if (desktop && item.status === 'draft' && !confirm) {
      const [title, ...body] = item.text.trim().split(/\r?\n/)
      return <article className="board-todo local-draft" key={item.id} data-todo-id={item.id} data-todo-status="draft"
        data-restoring-card={restoredText === item.text ? 'true' : undefined}
        onPointerDown={e => { if (!(e.target as Element).closest?.('button, summary')) e.currentTarget.dataset.pressing = 'true' }}
        onPointerUp={e => { delete e.currentTarget.dataset.pressing }}
        onPointerCancel={e => { delete e.currentTarget.dataset.pressing }}
        onPointerLeave={e => { delete e.currentTarget.dataset.pressing }}>
        <div className="todo-info">
          <CircleDashed size={15} aria-label="未发送" />
          {item.project && <span title={item.project}>{item.project}</span>}
          <details className="draft-actions" onToggle={e=>toggleDraft(e.currentTarget)} onBlur={e => {
            if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.open = false
          }} onKeyDown={e => {
            if (e.key === 'Escape') {
              e.currentTarget.open = false
              e.currentTarget.querySelector('summary')?.focus()
            }
          }}>
            <summary aria-label="待办操作"><Ellipsis size={16} aria-hidden /></summary>
            <div>
              <button type="button" data-todo-action="edit" disabled={!!edit}
                onClick={e => begin(e.currentTarget, item)}><Pencil size={14} aria-hidden />编辑待办</button>
              <button type="button" data-todo-action="remove" disabled={!!edit}
                onClick={e => { trigger.current = e.currentTarget; setRemoving(item); setNotice('') }}>
                <Trash2 size={14} aria-hidden />删除待办
              </button>
            </div>
          </details>
        </div>
        <p className="todo-copy" title={item.text}>{title}</p>
        {body.length > 0 && <p className="draft-body" title={item.text}>{body.join(' ')}</p>}
        <div className="card__meta">
          <button type="button" data-todo-action="compose" disabled={!!edit}
            aria-label="本机待办，交给 Super Agent，仍需手动发送" title="仅存此浏览器 · 交给 Super Agent，仍需手动发送"
            onClick={() => { setNotice(''); todos.handoff(item.id) }}>
            <Laptop size={15} aria-hidden />本机待办<ArrowUpRight size={13} aria-hidden />
          </button>
          <time title={new Date(item.updatedAt).toLocaleString('zh-CN')}>{localDate(item.updatedAt)}</time>
        </div>
      </article>
    }
    return <article className="board-todo" key={item.id} data-todo-id={item.id} data-todo-status={item.status}>
      <div className="todo-info">
        <span>{item.label}</span>
        {item.project && <span title={item.project}>{item.project}</span>}
      </div>
      <p className="todo-copy" title={item.text}>{item.text}</p>
      {item.taskIds.length > 0 && <div className="todo-tools">
        {item.taskIds.map((id, index) => !taskIds.has(id) ? <span key={id}>任务不在当前快照</span> : <button type="button" key={id} data-todo-action="open"
          onClick={() => onOpenTask(id)}>查看任务{item.taskIds.length > 1 ? ` ${index + 1}` : ''}<ArrowUpRight size={14} /></button>)}
      </div>}
      {confirm ? <div className="todo-tools" onKeyDown={event => {
        if (event.key === 'Escape') { event.preventDefault(); close() }
      }}>
        <span>{linked ? '仅清除本地记录？' : '删除这条本地待办？'}</span>
        <button type="button" autoFocus onClick={close}>取消</button>
        <button type="button" data-todo-action="confirm-remove" disabled={item.locked} onClick={(event) => {
          const snapshotText = item.text
          const targetRev = removing.revision
          const cardEl = event.currentTarget.closest<HTMLElement>('[data-todo-id]')
          const commit = () => {
            if (todos.remove(item.id, targetRev)) {
              setNotice(linked ? '已清除本地交接记录。' : '已删除本地待办。')
              if (!linked) {
                pushUndoToast({
                  text: '已删除本地待办',
                  restoredText: '待办已恢复',
                  onUndo: () => {
                    clearActiveShatter()
                    setRestoredText(snapshotText)
                    todos.create(snapshotText)
                    window.setTimeout(() => setRestoredText((cur) => (cur === snapshotText ? null : cur)), 300)
                  },
                })
              }
              close()
            }
          }
          if (cardEl && import.meta.env.MODE !== 'test') {
            triggerCardShatter(cardEl, commit, event.currentTarget)
          } else {
            commit()
          }
        }}>{linked ? '确认清除' : '确认删除'}</button>
      </div> : <div className="todo-tools">
        {item.canHandoff && <button type="button" data-todo-action="compose" disabled={!!edit}
          onClick={() => { setNotice(''); todos.handoff(item.id) }}>
          {item.status === 'editing' ? '继续编辑' : '交给 Super Agent'}<ArrowUpRight size={14} aria-hidden />
        </button>}
        {!linked && !item.locked && <button type="button" className="todo-icon" data-todo-action="edit"
          title="编辑待办" aria-label="编辑待办" disabled={!!edit} onClick={e => begin(e.currentTarget, item)}>
          <Pencil size={15} aria-hidden />
        </button>}
        {!item.locked && <button type="button" className="todo-icon" data-todo-action="remove" disabled={!!edit}
          title={linked ? '清除本地记录' : '删除待办'} aria-label={linked ? '清除本地记录' : '删除待办'}
          onClick={e => { trigger.current = e.currentTarget; setRemoving(item); setNotice('') }}>
          <Trash2 size={15} aria-hidden />
        </button>}
      </div>}
    </article>
  }

  return <div className="board-todos" data-editing={edit ? 'true' : undefined} data-has-todos={todos.rows.length > 0 ? 'true' : undefined}>
    <button type="button" ref={add} data-board-action="create-todo" aria-label="新建待办"
      title={!todos.ready ? '确认会话后可新建待办' : edit ? '请先保存或取消当前编辑' : '新建待办 · 仅存此浏览器，仍需手动发送'}
      aria-expanded={!!edit && !edit.original}
      aria-controls={edit ? editorId : undefined} disabled={!todos.ready || !!edit} onClick={e => begin(e.currentTarget)}>
      <Plus size={16} aria-hidden /><span>新建待办</span>
    </button>
    {edit && <form id={editorId} data-todo-editor="" aria-label={edit.original ? '编辑待办' : '新建待办'} onSubmit={e => { e.preventDefault(); save() }}>
      <div className="todo-editor__head">
        <label htmlFor={inputId}>{edit.original ? '编辑待办' : '待办内容'}</label>
        <span className="todo-editor__count" aria-hidden="true">{edit.text.length}/4000</span>
      </div>
      <textarea ref={input} id={inputId} aria-describedby={hintId} maxLength={4000} rows={3} value={edit.text} placeholder="记下要做的事…"
        title="Enter 保存 · Shift+Enter 换行" aria-keyshortcuts="Enter"
        onCompositionStart={() => { composing.current = true }}
        onCompositionEnd={() => { composing.current = false }}
        onBlur={() => { composing.current = false }}
        onChange={event => setEdit({ ...edit, text: event.target.value })}
        onKeyDown={e => {
          if (e.nativeEvent.isComposing || composing.current || e.keyCode === 229) return
          if (e.key === 'Escape') { e.preventDefault(); close() }
          if (isPlainEnterSubmit({
            key: e.key,
            shiftKey: e.shiftKey,
            repeat: e.repeat,
            isComposing: e.nativeEvent.isComposing,
            composing: composing.current,
            keyCode: e.keyCode || e.nativeEvent.keyCode,
          })) { e.preventDefault(); save() }
        }} />
      <p id={hintId} className="sr-only">按 Enter 保存，Shift+Enter 换行，按 Esc 取消。</p>
      <div className="todo-tools">
        <button type="button" data-todo-action="cancel" onClick={close}>取消</button>
        <button type="submit" data-todo-action="save" disabled={!todos.ready || !edit.text.trim()}>保存待办</button>
      </div>
    </form>}
    {todos.ready && !edit && !todos.error && !searching && !todos.rows.length && !todos.handedOff.length &&
      <p className="col__hint" data-mission-empty-column="todo"><Inbox size={16} aria-hidden="true" /><span>暂无待办</span></p>}
    <p className="todo-note">{project && <span>{project} · </span>}仅存此浏览器，交给 Super Agent 后仍需手动发送。</p>
    {todos.error ? <p role="alert">{todos.error}</p> : <p role="status" className="todo-note">
      {notice || (!todos.ready ? '确认会话后可查看和新建本机待办。' : searching && !todos.rows.length ? '未找到匹配的待办。' : '')}
    </p>}
    {todos.rows.map(row)}
    {todos.handedOff.length > 0 && <details data-todo-linked="">
      <summary>已交接 · {todos.handedOff.length}</summary>
      {todos.handedOff.map(row)}
    </details>}
  </div>
})
