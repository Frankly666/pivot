/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__ComposerContext.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:577 (data-act="dock-toggle")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import type { WorkItemDto } from '../../contracts/api'
import { CloseGlyph } from '../../ui/primitives'
import { attachmentSize } from './composerAttachments'
import type { ComposerAttachment } from './composerAttachments'

export function ComposerContext({ target, attachments, onRemoveTarget, onRemove, onRetry, onPreview, previewUrl, lockTarget = false }: {
  readonly target: WorkItemDto | null
  readonly attachments: readonly ComposerAttachment[]
  readonly onRemoveTarget: () => void
  readonly lockTarget?: boolean
  readonly onRemove: (key: string) => void
  readonly onRetry: (item: ComposerAttachment) => void
  readonly onPreview: (item: ComposerAttachment) => void
  readonly previewUrl: (handle: string) => string
}) {
  if (!target && !attachments.length) return null
  return <div className="mission-composer__context">
    {/* No `#{target.id}`: the kernel task id is not a product number. The goal names the task. */}
    {target ? <span className="mission-composer__chip">接续 <span className="min-w-0 truncate">{target.goal}</span>{lockTarget ? null : <button type="button" aria-label="移除任务引用" onClick={onRemoveTarget}><CloseGlyph /></button>}</span> : null}
    {attachments.map((item) => <span className={`mission-composer__chip is-${item.state}`} key={item.key}>
      {item.uploaded?.media_type.startsWith('image/') ? <img className="mission-composer__thumb" src={previewUrl(item.uploaded.handle)} alt="" /> : null}
      <span className="mission-composer__file-info"><button type="button" className="mission-composer__file" onClick={() => { if (item.state === 'failed') onRetry(item); else if (item.state === 'ready') onPreview(item) }} disabled={item.state !== 'ready' && item.state !== 'failed'}>{item.file.name}</button></span>
      <small>{item.state === 'uploading' ? '上传中…' : item.state === 'failed' ? item.error ?? '上传失败' : attachmentSize(item.file.size)}</small>
      {item.state === 'failed' ? <button type="button" onClick={() => onRetry(item)}>重试</button> : null}
      <button type="button" className="mission-composer__remove" aria-label={`移除 ${item.file.name}`} onClick={() => onRemove(item.key)}><CloseGlyph /></button>
    </span>)}
  </div>
}
