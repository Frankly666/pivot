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
const gateDecisions: Record<string, string> = {
  answer: '已答复', approve: '已批准', reject: '已拒绝', accept: '已采纳',
  rework: '已要求返工', cancel: '已取消', dismiss: '已忽略', stop: '已停止', continue: '继续执行',
}
export function displaySummary(text: string) {
  return text.trim()
    .replace(/^(watchdog:[a-z_]+|answer|done)(?=$|[ ：:])/, key => labels[key] ?? key)
    .replace(/^门禁已处理\s*[:：]\s*(answer|approve|reject|accept|rework|cancel|dismiss|stop|continue)(?=$|[\s，,。；;：:])/,
      (_match, decision: string) => `门禁已处理：${gateDecisions[decision] ?? decision}`)
}

const redundantGatePattern = /^门禁已处理\s*[:：]\s*(已答复|已批准|已拒绝|已采纳|已要求返工|已取消|已忽略|已停止|继续执行)$/
export function isRedundantGateSummary(kind: string, summary: string) {
  return kind.startsWith('gate_') && redundantGatePattern.test(summary)
}
