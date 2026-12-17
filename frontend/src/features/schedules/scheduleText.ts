import { dayNames, editor, localTime, type Editor } from './schedule'

/** Invoked only by explicit work-composer gestures, never by chat history,
 * daily questions, pasted source files, data from a task, or model output. */
export function scheduleCommand(raw: string): string | null {
  const text = raw.trim()
  const cmd = /^\/(?:定时|schedule)(?:\s+([\s\S]*))?$/i.exec(text)
  if (cmd) return cmd[1]?.trim() ?? ''
  if (!text || text.length > 500 || /[\n\r\x60{}?？]|(?:不要|不必|无需|不用|不再|别再|别提醒|取消|停止提醒|如何|怎么|举例|示例|能否|是否|为什么|该不该|能不能|可不可以|是不是|什么意思|有必要|哪种|什么是|能做什么)|[吗呢么][。！!]*$/.test(text)) return null
  const lead = text.replace(/^(?:请|麻烦)?(?:帮我|给我)?/, '')
  if (!/^(?:每|工作日|今[天晚]|明[天早晚]|后天|\d{4}-\d\d-\d\d|提醒我|定时提醒|新建定时|设置定时)/.test(lead)) return null
  if (!/(?:每天|每日|每周|每隔?\s*\d+\s*(?:分钟|小时)|工作日|今天|今晚|明天|明早|明晚|后天|\d{4}-\d\d-\d\d|定时)/.test(lead)) return null
  return /提醒我|提醒一下|定时提醒|新建定时|设置定时/.test(lead) ||
    /(?:检查|巡检|查看|监控).*(?:失败任务|待处理任务|任务状态|状态变化)/.test(lead) ? text : null
}

const two = (v: number) => String(v).padStart(2, '0')

function parseClock(text: string) {
  const clocks = [...text.matchAll(/(上午|早上|下午|晚上|中午|今晚|明晚|明早)?\s*(\d{1,2})\s*(?:[:：]\s*(\d{1,2})|[点时]\s*(?:(半)|(\d{1,2})分?)?)/g)]
  if (clocks.length !== 1) return ''
  const [, period, hh, mm, half, minutes] = clocks[0]
  let h = +hh
  const m = half ? 30 : +(mm ?? minutes ?? '0')
  if (period && (h > 12 || h < 1)) return ''
  if (period && /下午|晚上|今晚|明晚/.test(period) && h < 12) h += 12
  if (period === '中午' && h < 11) return ''
  if (period && /上午|早上|明早/.test(period) && h === 12) return ''
  return h <= 23 && m <= 59 ? two(h) + ':' + two(m) : ''
}

/** Prefill only what is explicit. The user sees the original sentence and edits
 * the draft before any preview. Server owns next runs and timezone validation. */
export function seedEditor(text: string, now = new Date(), zone?: string): Editor {
  const e = editor()
  if (!text) return e
  e.timezone = zone || e.timezone
  const namedZone = text.match(/\b[A-Za-z_]+\/[A-Za-z_]+(?:\/[A-Za-z_]+)?\b/)?.[0]
  if (/北京时间|上海时间/.test(text)) e.timezone = 'Asia/Shanghai'
  else if (namedZone && namedZone.includes('/') && /^(Asia|Europe|America|Pacific|Africa|Australia|Atlantic|Indian|Etc)\//.test(namedZone)) {
    try { new Intl.DateTimeFormat('zh-CN', { timeZone: namedZone }); e.timezone = namedZone }
    catch { e.timezone = '' }
  }
  const date = localTime(now.toISOString(), e.timezone || 'UTC').slice(0, 10)
  const interval = text.match(/每隔?\s*(\d+)\s*(?:分钟|小时)/)
  const weekly = text.replaceAll('星期','周').match(/每周\s*([一二三四五六日天](?:\s*[至到~－—\-、,，和]\s*周?[一二三四五六日天])*)/)
  const day = text.match(/\d{4}-\d\d-\d\d|今天|今晚|明天|明早|明晚|后天/)?.[0]
  const clock = parseClock(text)
  if (interval) {
    e.type = 'interval'
    e.minutes = String(+interval[1] * (interval[0].includes('小时') ? 60 : 1))
  } else if (weekly || text.includes('工作日')) {
    e.type = 'weekly'
    const days = weekly?.[1].replace(/[\s周]/g,'').replaceAll('天','日') ?? '一至五'
    const parts = days.split(/[至到~－—\-]/)
    if (parts.length === 1) {
      e.weekdays = [...new Set(days.split(/[、,，和]/).map(c => dayNames.indexOf(c) + 1))]
    } else if (parts.length === 2 && parts.every(c => c.length === 1)) {
      const start = dayNames.indexOf(parts[0]), end = dayNames.indexOf(parts[1])
      if (end >= start) e.weekdays = dayNames.slice(start,end + 1).map((_,i) => i + start + 1)
    }
    e.at = clock
  } else if (/每天|每日/.test(text)) {
    e.type = 'daily'
    e.at = clock
  } else if (day) {
    e.type = 'once'
    const local = /^\d/.test(day) ? day : new Date(Date.parse(date) + (day.startsWith('明') ? 1 : day === '后天' ? 2 : 0) * 86400000).toISOString().slice(0,10)
    e.at = clock ? local + 'T' + clock : ''
  }
  if (/月底(?:结束|截止|停止)|到本月底/.test(text)) {
    const [y,m] = date.split('-').map(Number)
    e.end = new Date(Date.UTC(y, m, 0)).toISOString().slice(0,10) + 'T23:59'
  }
  const inspect = text.match(/(?:检查|巡检|查看|监控)\s*([\w./-]+)?[^，,。；\n]*(失败任务|待处理任务|任务状态|状态变化)/)
  if (inspect) {
    e.kind = 'inspect'
    if (e.type === 'once') { e.type = ''; e.at = '' }
    e.watch = inspect[2] === '失败任务' ? 'failed' : inspect[2] === '待处理任务' ? 'waiting' : 'status'
    const target = inspect[1]
    if (target?.startsWith('tsk_')) e.scope = 'task:' + target
    else if (target) e.scope = 'repo:' + target
    else if (/整个工作区|全部项目|所有项目/.test(text)) e.scope = 'all'
    e.title = ((target ? target + ' · ' : '') + inspect[2]).slice(0,80)
  } else {
    e.body = text.replace(/^.*?提醒(?:我|一下)?[：:\s]*/, '').trim()
    e.title = e.body.slice(0, 48)
  }
  return e
}
