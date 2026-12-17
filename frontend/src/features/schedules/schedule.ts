import type { ScheduleAction, ScheduleDraft, SchedulePlan, ScheduleRule, Watch } from '../../contracts/schedules'
import { TransportError } from '../../lib/transport'

export const states = { active: '已启用', paused: '已暂停', completed: '已结束', archived: '已归档' }
export const watches = { failed: '新增失败任务', waiting: '新增待处理任务', status: '任务状态变化' }
export const dayNames = ['一', '二', '三', '四', '五', '六', '日']
export const controls: Record<ScheduleAction, string> = {
  pause: '暂停', resume: '恢复', skip: '跳过下次', run: '立即运行一次', archive: '归档', read: '标为已读',
}

export function actions(plan: SchedulePlan): ScheduleAction[] {
  const choices: ScheduleAction[] = []
  if (plan.unread_count > 0 && plan.last_run) choices.push('read')
  if (plan.state === 'active') choices.push('pause', 'run', 'skip')
  if (plan.state === 'paused') choices.push('resume', 'run')
  if (plan.state !== 'archived') choices.push('archive')
  return choices
}

export function ruleLabel(rule: ScheduleRule) {
  if (rule.type === 'interval') return '每 ' + rule.minutes + ' 分钟'
  if (rule.type === 'weekly') return (rule.weekdays.join(',') === '1,2,3,4,5' ? '周一至周五' : '每周' + rule.weekdays.map(d => dayNames[d - 1]).join('、')) + ' ' + rule.at
  return rule.type === 'daily' ? '每天 ' + rule.at : rule.at.replace('T', ' ')
}

export function localTime(iso: string, timeZone: string) {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).formatToParts(new Date(iso))
  const p = Object.fromEntries(parts.map(part => [part.type, part.value]))
  return p.year + '-' + p.month + '-' + p.day + 'T' + p.hour + ':' + p.minute
}

export function when(iso: string | null, zone: string) {
  if (!iso) return '—'
  try { return localTime(iso, zone).replace('T', ' ') }
  catch { return iso }
}

// Convert a local end boundary to a unique instant. Do not use the browser's zone.
// Reject gaps and folds; the API owns recurrence, previews and overdue rules.
export function endInstant(local: string, zone: string) {
  const guess = Date.parse(local + 'Z')
  const candidates = new Set<string>()
  for (const delta of [-86400000, 86400000]) {
    const stamp = new Date(guess + delta).toISOString()
    const offset = Date.parse(localTime(stamp, zone) + 'Z') - Date.parse(stamp)
    const candidate = new Date(guess - offset).toISOString()
    if (localTime(candidate, zone) === local) candidates.add(candidate)
  }
  if (candidates.size !== 1) throw new Error('该结束时间在所选时区重复或不存在，请换一个时间。')
  return [...candidates][0]
}

export type Editor = {
  title: string; kind: ScheduleDraft['kind']; body: string; timezone: string
  type: ScheduleRule['type'] | ''; at: string; minutes: string; weekdays: number[]; end: string
  watch: Watch | ''; scope: string
}

export function editor(d?: ScheduleDraft): Editor {
  const rule = d?.schedule
  const timezone = d?.timezone || Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  return {
    title: d?.title ?? '', kind: d?.kind ?? 'reminder', body: d?.body ?? '', timezone,
    type: rule?.type ?? '', at: rule && 'at' in rule ? rule.at : '',
    minutes: rule?.type === 'interval' ? String(rule.minutes) : '',
    weekdays: rule?.type === 'weekly' ? rule.weekdays : [],
    end: d?.end_at ? localTime(d.end_at, timezone) : '',
    watch: d?.watch ?? '', scope: d?.task_id ? 'task:' + d.task_id : d?.repo ? 'repo:' + d.repo : d?.kind === 'inspect' ? 'all' : '',
  }
}

export function toDraft(e: Editor): ScheduleDraft {
  const timezone = e.timezone.trim()
  if (!e.title.trim()) throw new Error('请填写计划名称。')
  if (!e.type) throw new Error('请选择执行频率。')
  try { new Intl.DateTimeFormat('zh-CN', { timeZone: timezone }) }
  catch { throw new Error('请使用有效时区，如 Asia/Shanghai。') }
  if (e.type === 'interval' && (!Number.isInteger(+e.minutes) || +e.minutes < 15 || +e.minutes > 43200))
    throw new Error('请输入 15 至 43200 之间的整数分钟数。')
  if (e.type !== 'interval' && !e.at) throw new Error('请填写执行时间。')
  if (e.type === 'weekly' && !e.weekdays.length) throw new Error('请至少选择一天。')
  const schedule: ScheduleRule = e.type === 'interval' ? { type: 'interval', minutes: +e.minutes }
    : e.type === 'weekly' ? { type: 'weekly', at: e.at, weekdays: [...e.weekdays].sort() }
      : { type: e.type, at: e.at }
  const draft: ScheduleDraft = {
    title: e.title.trim(), kind: e.kind, timezone, schedule, body: '',
    end_at: e.type !== 'once' && e.end ? endInstant(e.end, timezone) : null,
  }
  if (e.kind === 'reminder') {
    if (!e.body.trim()) throw new Error('请填写提醒内容。')
    return { ...draft, body: e.body.trim() }
  }
  if (e.type === 'once') throw new Error('巡检需要先建立基线，请选择重复频率。')
  const task_id = e.scope.startsWith('task:') ? e.scope.slice(5) : null
  const repo = e.scope.startsWith('repo:') ? e.scope.slice(5) : null
  if (!task_id && !repo && e.scope !== 'all') throw new Error('请明确选择巡检范围。')
  if (!e.watch) throw new Error('请选择要关注的变化。')
  if (e.watch === 'status' && !task_id) throw new Error('查看状态变化需要指定一张任务卡。')
  return { ...draft, watch: e.watch, repo, task_id }
}

export function scheduleError(cause: unknown, writing = false) {
  if (cause instanceof TransportError) {
    if (cause.status === 403) return '需要工作区主人权限，请重新登录后刷新。'
    if (cause.status === 409) return '计划已有更新，请刷新后重新核对。'
    if (cause.status < 500) return cause.message
  }
  return writing ? '未确认服务器是否已处理。可用原请求重试，或关闭后刷新列表核对。' : '请求未完成，请检查连接后重试。'
}

// A retry belongs to the pending operation; only a new operation gets a new UUID.
export function requestId() {
  if (crypto.randomUUID) return crypto.randomUUID()
  const b = crypto.getRandomValues(new Uint8Array(16))
  b[6] = (b[6] & 15) | 64
  b[8] = (b[8] & 63) | 128
  return Array.from(b, (v, i) => ([4, 6, 8, 10].includes(i) ? '-' : '') + v.toString(16).padStart(2, '0')).join('')
}
