import { isCloud, isIntranetHttp } from './cloud'
import { requestUuid } from './ids'

/** Private commands never go into ordinary chat history, model prompts or the retry queue. */
export type DraftAction = 'preview' | 'confirm' | 'list' | 'publish-skill'
export type DraftRequest = (action: DraftAction, body: string, commandId?: string) => Promise<{
  state?: string; id?: string; sha256?: string; enabled?: boolean
  draft?: Draft; drafts?: Draft[]
}>
interface Draft {
  kind: string; name: string; spec: Record<string, unknown>; enabled: false; auto_attach: false; sha256?: string
}

export function privateCommand(text: string) {
  return text.startsWith('/安装') || text.startsWith('/确认安装')
}

const sha = /^[a-f0-9]{64}$/
const show = (draft: Draft) => `${draft.kind} · ${draft.name}\n${JSON.stringify(draft.spec, null, 2)}`

export async function reviewDraft(text: string, request: DraftRequest, confirm: (message: string) => boolean): Promise<string> {
  // A fresh per-review correlation ID lives only in this closure, not in chat/history.
  const command = isCloud() && isIntranetHttp() ? requestUuid() : undefined
  const send: DraftRequest = command ? (action, body) => request(action, body, command) : request
  const publish = /^\/安装到工作区\s+([a-z][a-z0-9-]{0,47})$/.exec(text)
  if (publish) {
    const library = await send('list', '{}')
    const skill = library.drafts?.find((d) => d.kind === 'skill' && d.name === publish[1])
    if (!skill || !skill.sha256 || !sha.test(skill.sha256)) throw new Error('未找到此私有 Skill。')
    if (command && (!library.id || !/^[A-Za-z0-9_-]{32}$/.test(library.id))) throw new Error('请重新核对私有 Skill。')
    if (!confirm(`将此 Skill 仅加入工作区，仍为停用状态？\n${show(skill)}\nSHA-256: ${skill.sha256}`)) return '已取消加入工作区。'
    const result = await send('publish-skill', JSON.stringify({
      name: skill.name, sha256: skill.sha256, confirm: true, ...(command ? { id: library.id } : {}),
    }))
    if (result.state !== 'workspace' || result.sha256 !== skill.sha256 || result.enabled !== false) throw new Error('请重新核对工作区状态。')
    return '已加入工作区，尚未启用。'
  }
  const payload = /^\/安装\s+(\{[\s\S]*\})$/.exec(text)
  if (!payload) throw new Error('请发送 Super Agent 建议的 /安装 和完整声明，先预览再确认。')
  // Send the original JSON, not a parsed object: the server must catch duplicate keys.
  const { state, draft, id, sha256 } = await send('preview', payload[1])
  if (state !== 'preview' || !draft || draft.enabled !== false || draft.auto_attach !== false ||
      !id || !/^[A-Za-z0-9_-]{32}$/.test(id) || !sha256 || !sha.test(sha256)) throw new Error('预览无效，未保存。')
  if (!confirm(`只保存为私有草稿，不运行、不连接、不自动挂载。确认？\n${show(draft)}\nSHA-256: ${sha256}`)) return '已取消，未保存。'
  const saved = await send('confirm', JSON.stringify({ id, sha256 }))
  if (saved.state !== 'private' || saved.sha256 !== sha256 || saved.enabled !== false) throw new Error('请重新核对私有库状态。')
  return draft.kind === 'skill' ? `已存私有草稿，未启用。可另发 /安装到工作区 ${draft.name}` : '已存私有草稿，未启用。'
}
