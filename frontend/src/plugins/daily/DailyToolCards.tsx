import { useId, useState } from 'react'
import {
  AlertCircle,
  Check,
  ChevronDown,
  ChevronRight,
  FileEdit,
  FileText,
  FolderOpen,
  ListTodo,
  Search,
  Terminal,
} from 'lucide-react'
import type { ToolRunItem, ToolRunsBlock } from '../../contracts/daily'
import { CopyButton } from '../../features/mission/CopyButton'

function formatDuration(ms?: number): string | null {
  if (ms == null || !Number.isFinite(ms) || ms < 0) return null
  return ms < 1000 ? `${Math.round(ms)}ms` : `${(ms / 1000).toFixed(1)}s`
}

function itemIcon(kind: ToolRunItem['kind']) {
  switch (kind) {
    case 'command': return Terminal
    case 'read_file': return FileText
    case 'write_file': return FileEdit
    case 'list_files': return FolderOpen
    case 'search': return Search
    case 'tasks': return ListTodo
    default: return FileText
  }
}

function ToolRunEntry({ item }: { readonly item: ToolRunItem }) {
  const [showOut, setShowOut] = useState(!item.ok && Boolean(item.output))
  const outId = useId()
  const Icon = itemIcon(item.kind)
  const dur = formatDuration(item.duration_ms)
  const hasOutput = Boolean(item.output && item.output.trim())
  const isCommand = item.kind === 'command'
  return (
    <li className="daily-tool" data-tool-kind={item.kind} data-tool-ok={item.ok ? 'true' : 'false'}>
      <div className="daily-tool__head">
        <span className="daily-tool__status" aria-hidden>
          {item.ok ? <Check size={12} /> : <AlertCircle size={12} />}
        </span>
        <Icon size={12} className="daily-tool__icon" aria-hidden />
        {isCommand && item.command ? (
          <code className="daily-tool__cmd">$ {item.command}</code>
        ) : (
          <span className="daily-tool__label">{item.label}</span>
        )}
        {isCommand && item.exit_code != null && (
          <span className={`daily-tool__badge${item.ok ? '' : ' is-err'}`}>exit {item.exit_code}</span>
        )}
        {!isCommand && item.summary && (
          <span className="daily-tool__meta">{item.summary}</span>
        )}
        {dur && <span className="daily-tool__meta">{dur}</span>}
        {isCommand && item.command && (
          <CopyButton text={item.command} label="复制命令" />
        )}
        {hasOutput && (
          <button
            type="button"
            className="daily-tool__toggle"
            aria-expanded={showOut}
            aria-controls={outId}
            onClick={() => setShowOut(v => !v)}
          >
            {showOut ? '收起输出' : '查看输出'}
          </button>
        )}
      </div>
      {isCommand && item.cwd && (
        <div className="daily-tool__cwd">{item.cwd}</div>
      )}
      {hasOutput && showOut && (
        <pre id={outId} className="daily-tool__out">{item.output}</pre>
      )}
    </li>
  )
}

function summarizeToolRuns(items: readonly ToolRunItem[]): string {
  const counts = new Map<ToolRunItem['kind'], number>()
  for (const item of items) counts.set(item.kind, (counts.get(item.kind) ?? 0) + 1)
  const parts: string[] = []
  const push = (kind: ToolRunItem['kind'], text: (n: number) => string) => {
    const n = counts.get(kind) ?? 0
    if (n > 0) parts.push(text(n))
  }
  push('command', n => `运行 ${n} 条命令`)
  push('read_file', n => `读取 ${n} 个文件`)
  push('write_file', n => `写入 ${n} 个文件`)
  push('list_files', n => `查看 ${n} 个目录`)
  push('search', n => `搜索 ${n} 次`)
  push('tasks', n => `操作 ${n} 次任务`)
  push('config', n => `检查 ${n} 项配置`)
  return parts.join(' · ') || `执行 ${items.length} 项操作`
}

export function ToolRunsRow({ block }: { readonly block: ToolRunsBlock }) {
  const items = block.items
  const hasErrors = items.some(item => !item.ok)
  const cmdCount = items.filter(item => item.kind === 'command').length
  const totalMs = items.reduce((sum, item) => sum + (item.duration_ms ?? 0), 0)
  const [open, setOpen] = useState(hasErrors || cmdCount <= 2)
  const listId = useId()
  if (!items.length) return null
  const headline = summarizeToolRuns(items)
  const totalDur = formatDuration(totalMs)
  return (
    <div className="daily-tools" data-daily-tools={items.length} data-has-error={hasErrors || undefined}>
      <button
        type="button"
        className="daily-trace__toggle"
        aria-expanded={open}
        aria-controls={listId}
        onClick={() => setOpen(v => !v)}
      >
        <Terminal size={12} aria-hidden />
        <span>
          {hasErrors ? `${headline}（含失败）` : headline}
          {totalDur ? ` · ${totalDur}` : ''}
        </span>
        {open ? <ChevronDown size={12} aria-hidden /> : <ChevronRight size={12} aria-hidden />}
      </button>
      {open && (
        <ul id={listId} className="daily-tools__list">
          {items.map((item, idx) => (
            <ToolRunEntry key={item.id || `tr-${idx}`} item={item} />
          ))}
        </ul>
      )}
    </div>
  )
}
