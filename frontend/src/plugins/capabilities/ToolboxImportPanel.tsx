import type { ChangeEvent, ReactNode, RefObject } from 'react'
import { FileText } from 'lucide-react'
import type { ToolboxSource } from '../../contracts/toolbox'
import { checkText } from './toolboxInput'

export interface ToolboxImportPanelProps {
  readonly command: boolean
  readonly sheet: boolean
  readonly cloud: boolean
  readonly busy: boolean
  readonly source: ToolboxSource
  readonly skill: boolean
  readonly needsIdentity: boolean
  readonly file: RefObject<HTMLInputElement | null>
  readonly templates: ReactNode
  readonly onEdit: (next: ToolboxSource) => void
  readonly onReadFile: (file: File) => void
  readonly onError: (message: string) => void
}

export function ToolboxImportPanel({ command, sheet, cloud, busy, source, skill, needsIdentity, file, templates, onEdit, onReadFile, onError }: ToolboxImportPanelProps) {
  const selectFile = (event: ChangeEvent<HTMLInputElement>) => {
    const selected = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    if (selected) onReadFile(selected)
  }
  return <>
    {command ? !sheet && <>
      <p>只使用你在指令后填写或在这里选择的步骤。不会发送消息，也不会读取对话、任务记录或附件。</p>
      {templates}
    </> : <>
      <p>单个 UTF-8 文件，最多 16 KiB。也可以直接粘贴正文。请先移除个人信息、公司资料和凭据。</p>
      <input hidden ref={file} type="file" accept=".md,.json" aria-label="选择 SKILL.md 或 MCP JSON" onChange={selectFile} />
      <div className="tb-actions">
        <button type="button" className="p2p-btn" disabled={busy} onClick={() => file.current?.click()}><FileText aria-hidden size={16} />选择文件</button>
        <details><summary>支持的格式</summary>
          <p>SKILL.md：纯 Markdown，可含简单 name、description 头部。不支持代码块、HTML、附件或目录包。</p>
          <p>MCP JSON：mcpServers 内仅一个公开 HTTPS 服务，仅 url 和可选的 type: "http"。不支持命令、环境变量、请求头或查询参数。</p>
          <pre>{'{"mcpServers":{"docs":{"url":"https://docs.example.org/mcp"}}}'}</pre>
        </details>
      </div>
    </>}
    <label>{sheet ? <span className="tb-field-name">技能步骤</span> : command ? '可复用步骤 · SKILL.md' : 'SKILL.md 或 MCP JSON'}
      <textarea data-toolbox-source="" disabled={busy} rows={sheet ? 3 : 7} spellCheck={false} autoComplete="off"
        placeholder={command ? '写下通用做法，不要包含本次任务的具体数据。' : '选择文件或粘贴正文…'} value={source.content}
        onPaste={event => { try { checkText(event.clipboardData.getData('text')) } catch (cause) { event.preventDefault(); onError((cause as Error).message) } }}
        onChange={event => { const value = sourceOf(event.target.value, command); onEdit({ ...source, ...value, slug: value.kind === 'skill' ? source.slug : undefined }) }} />
    </label>
    {sheet && templates && <details><summary tabIndex={0}>从模板开始</summary>{templates}</details>}
    {command && !sheet && <div className="tb-actions" aria-label="加入通用步骤">
      {['列依据', '标缺项', '分段交付'].map((label, index) => {
        const step = ['标注每条结论对应的来源。', '缺少依据时标记为未核实。', '按结论、风险和待办分段交付。'][index]!
        return <button type="button" className="p2p-btn" key={step} disabled={busy || source.content.includes(step)} onClick={() => onEdit({ ...source, content: [source.content.trimEnd(), '- ' + step].filter(Boolean).join('\n') })}>+ {label}</button>
      })}
    </div>}
    {(!sheet || needsIdentity || source.name || source.slug) && <details>
      <summary tabIndex={sheet ? 0 : undefined}>{sheet ? '更改名称和标识' : '名称和标识 · 默认自动生成'}</summary>
      <label>名称<input maxLength={60} autoComplete="off" disabled={busy} value={source.name ?? ''} onChange={event => onEdit({ ...source, name: event.target.value || undefined })} /></label>
      {skill ? <label>标识<input maxLength={40} autoComplete="off" placeholder="如 brief-check" disabled={busy} value={source.slug ?? ''} onChange={event => onEdit({ ...source, slug: event.target.value || undefined })} /></label>
        : <p>服务标识取自 mcpServers 的键名。如需更名，请修改 JSON。</p>}
    </details>}
    {sheet ? <p>预览仅在本机校验，不含对话或附件。请先移除敏感信息。</p>
      : <p>{cloud ? '预览将把上方内容交给受保护的内网主人工作台校验，不保存、不执行。请勿提交敏感内容。'
        : '预览将把上方内容交给本机控制服务校验，不保存、不执行。请勿提交敏感内容。'}</p>}
  </>
}

function sourceOf(text: string, command: boolean): ToolboxSource {
  return { kind: !command && text.trimStart().startsWith('{') ? 'mcp' : 'skill', content: text }
}
