import { TransportError } from '../../lib/transport'

export const MANIFEST_LIMIT = 16 * 1024

// Static, credential-free example. Never populate or submit the form automatically.
export const EXAMPLE_WORKFLOW = `apiVersion: pivot.plugin/v1
name: brief-review
version: "1.0.0"
summary: 依据原文核对一份摘要
when_to_use: 用户同时给出原文和摘要，要求逐项核实事实时
access: readonly
outputs: [report]
runner: {executor: claude-code, model: workbuddy/hy4std, timeout_s: 300}
coordination:
  prompt: 逐条列出原文依据及差异。没有原文时请求补充，不推测结论。
ui: {renderer: report}
`

/** Only read the explicitly selected file. Do not unpack, resolve includes,
 * load executable modules, render Markdown, or interpret the YAML locally. */
export async function readWorkflow(file: Pick<File, 'name' | 'size' | 'arrayBuffer'>) {
  if (file.name !== 'plugin.yaml') throw new Error('请选择单个 plugin.yaml，不支持压缩包、脚本或其他文件。')
  if (file.size > MANIFEST_LIMIT) throw new Error('文件超过 16 KiB，请缩减清单后重试。')
  let source: string
  try { source = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(await file.arrayBuffer()) }
  catch { throw new Error('无法读取文件，请使用 UTF-8 编码的纯文本。') }
  if (!source.trim()) throw new Error('清单为空，请重新选择。')
  if (/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u202A-\u202E\u2066-\u2069]/u.test(source)) {
    throw new Error('清单含二进制或隐藏方向控制字符，请检查原文。')
  }
  if (/(?:password|secret|token|api[_-]?key)\s*[:=]\s*\S|-----BEGIN [A-Z ]*PRIVATE KEY-----/i.test(source)) {
    throw new Error('清单疑似含凭据。请移除密钥、口令和令牌后重新选择。')
  }
  return source
}

/** Server validation details may quote user content. Keep them out of
 * notifications, logs and unrelated views. */
export function workflowError(error: unknown, saving = false) {
  const status = error instanceof TransportError ? error.status : 0
  if ([401, 403, 404].includes(status)) return '此入口仅限同源本机的已认证主人。当前无权访问或服务未开放。'
  if (status === 409) return '预览已失效或已有同名插件。请重新预览；如标识冲突，请更名后再试。'
  if (status === 413) return '清单过大，请将 plugin.yaml 控制在 16 KiB 以内。'
  if (status === 422 || status === 400) return '清单未通过校验。请核对 YAML 格式、只读权限、模型和字段范围。'
  return saving ? '未能确认导入结果。请先重新读取已导入目录，再决定是否重试。' : '无法完成请求，请检查连接后重试。'
}
