import { useEffect, useState } from 'react'
import { AlertCircle, Bot, Brain, Check, Eye, FileText, FolderSearch, ListChecks, Search, SquareTerminal } from 'lucide-react'
import type { TaskEventDto } from '../../contracts/api'
import type { TurnLivePhase, TurnStepKind } from '../../lib/turnStatus'
import { eventLabel } from '../../lib/labels'
import { displaySummary } from './summaryText'

export function formatElapsed(sec: number): string {
  if (sec < 60) return `${Math.max(0, sec)}s`
  const min = Math.floor(sec / 60), rem = sec % 60
  return rem ? `${min}m ${rem}s` : `${min}m`
}
export function formatMs(ms?: number): string | null {
  if (ms == null || !Number.isFinite(ms)) return null
  if (ms < 1000) return `${Math.max(1, Math.round(ms))}ms`
  const sec = ms / 1000
  return sec < 10 ? `${sec.toFixed(1)}s` : `${Math.round(sec)}s`
}
export function stepKindIcon(kind: TurnStepKind | 'artifact' | 'warn' | 'done' | 'gate') {
  switch (kind) {
    case 'search': return Search
    case 'read': return Eye
    case 'find': return FolderSearch
    case 'plan': return ListChecks
    case 'dispatch': return Bot
    case 'think': return Brain
    case 'artifact': return FileText
    case 'warn': return AlertCircle
    case 'done': return Check
    default: return SquareTerminal
  }
}
export function humanizeProcessEvent(event: TaskEventDto): { kind: TurnStepKind | 'artifact' | 'warn' | 'done' | 'gate'; text: string; raw?: string; tone?: 'warn' | 'danger' | 'ok' | 'muted' } {
  const raw = (event.summary || '').trim()
  if (event.kind === 'event_rejected') return { kind: 'warn', text: raw.includes('empty_or_placeholder_conclusion') ? '回执摘要未提取出有效结论，已自动补交' : raw.includes('no_action_without_checks_and_reason') ? '回执校验未通过（缺少可核验结论或含待办/否定措辞）' : '回执校验未通过', raw, tone: 'warn' }
  if (event.kind === 'coordination_failed') return { kind: 'warn', text: raw.includes('自动重试') ? '汇总遇到波动，已保留记录并自动重试' : '汇总暂未完成，已保留现有记录', raw, tone: 'warn' }
  if (event.kind === 'completed') { const clean = raw.replace(/^#+\s*/, '').replace(/\s+##\s.*$/, '').trim(); const short = clean.length > 56 ? clean.slice(0, 55) + '…' : clean; return { kind: 'done', text: short ? `执行完成 · ${short}` : '执行完成', raw, tone: 'ok' } }
  if (event.kind === 'artifact_registered') { const name = raw.replace(/^产物已登记\s+/, '').trim(); return { kind: 'artifact', text: name ? `已登记产物 · ${name}` : '已登记产物', raw, tone: 'muted' } }
  if (event.kind === 'job_leased' || event.kind === 'leased') return { kind: 'dispatch', text: raw.replace(/^Worker (.+) 已领取任务$/, '$1 已领取任务') || 'Worker 已领取任务', raw }
  if (event.kind === 'task_created' || event.kind === 'created') return { kind: 'plan', text: raw ? `创建任务 · ${raw}` : '创建任务', raw }
  if (event.kind === 'job_dispatched') { const short = raw.length > 60 ? raw.slice(0, 59) + '…' : raw; return { kind: 'dispatch', text: short ? `派发步骤 · ${short}` : '派发步骤', raw } }
  if (event.kind === 'probe_review') return { kind: 'search', text: raw ? `巡检复核 · ${raw}` : '巡检复核', raw }
  if (event.kind === 'probe_corrected') return { kind: 'warn', text: raw ? `范围纠偏 · ${raw}` : '范围纠偏', raw, tone: 'warn' }
  if (event.kind === 'probe_blocked') return { kind: 'warn', text: raw ? `探针拦截 · ${raw}` : '探针拦截', raw, tone: 'danger' }
  if (event.kind.startsWith('gate_')) return { kind: 'gate', text: eventLabel(event.kind), raw }
  if (event.kind === 'progress') { const text = displaySummary(raw); if (/^读取\s/.test(text)) return { kind: 'read', text: `已${text}`, raw }; if (/^搜索\s/.test(text)) return { kind: 'search', text: `已${text}`, raw }; if (/^(查找|列出)\s/.test(text)) return { kind: 'find', text: `已${text}`, raw }; if (/^(修改|写入)\s/.test(text)) return { kind: 'command', text: `已${text}`, raw }; if (/^运行命令/.test(text)) return { kind: 'command', text: `已${text}`, raw }; return { kind: 'command', text: text || '执行中…', raw } }
  const label = eventLabel(event.kind), text = displaySummary(raw)
  return { kind: 'command', text: text && text !== label ? `${label} · ${text}` : label, raw }
}
export function useActivityTick(active: boolean) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => { if (!active) return; setNow(Date.now()); const timer = window.setInterval(() => { if (!document.hidden) setNow(Date.now()) }, 1000); return () => window.clearInterval(timer) }, [active])
  return now
}
export const activityPhases: readonly { key: string; label: string }[] = [
  { key: 'understand', label: '理解目标' }, { key: 'retrieve', label: '检索上下文 / 能力目录' }, { key: 'decide', label: '生成决策 / 派单' },
]
export function phaseIndex(phase: TurnLivePhase): number {
  if (phase === 'connecting' || phase === 'thinking' || phase === 'retrying') return 0
  if (phase === 'tool_running') return 1
  return 2
}
