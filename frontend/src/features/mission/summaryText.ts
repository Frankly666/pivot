/** A ledger summary can be flattened and cut mid-span. Leave the full report untouched. */
export function cleanMarkdownSnippet(raw: string) {
  let text = raw.trim()
  if (!text.includes('\n')) {
    text = text.replace(/\s+#{2,4}\s+/g, '\n\n').replace(/\s+```(\w*)\s+/g, '\n\n```$1\n')
  }
  if ((text.match(/```/g) ?? []).length % 2) return text + '\n```'
  if ((text.match(/`/g) ?? []).length % 2) text += '`'
  if ((text.match(/\*\*/g) ?? []).length % 2) text += '**'
  return text
}

const labels: Record<string, string> = {
  'watchdog:scope': '检测到执行范围偏移', 'watchdog:silence': '长时间没有输出',
  'watchdog:oscillation': '检测到反复切换', 'watchdog:repeat': '检测到重复操作', answer: '已回答', done: '已完成',
}
export function displaySummary(text: string) {
  return text.trim().replace(/^(watchdog:[a-z_]+|answer|done)(?=$|[ ：:])/,
    key => labels[key] ?? key)
}
