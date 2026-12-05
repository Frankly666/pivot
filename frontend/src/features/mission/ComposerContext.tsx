import type { WorkItemDto } from '../../contracts/api'
import { CloseGlyph } from '../../ui/primitives'
import { attachmentSize } from './composerAttachments'
import type { ComposerAttachment } from './composerAttachments'

export function ComposerContext({ target, attachments, onRemoveTarget, onRemove, onRetry, onPreview, previewUrl }: {
  readonly target: WorkItemDto | null
  readonly attachments: readonly ComposerAttachment[]
  readonly onRemoveTarget: () => void
  readonly onRemove: (key: string) => void
  readonly onRetry: (item: ComposerAttachment) => void
  readonly onPreview: (item: ComposerAttachment) => void
  readonly previewUrl: (handle: string) => string
}) {
  if (!target && !attachments.length) return null
  return <div className="mission-composer__context">
    {target ? <span className="mission-composer__chip">接续 #{target.id}<button type="button" aria-label="移除任务引用" onClick={onRemoveTarget}><CloseGlyph /></button></span> : null}
    {attachments.map((item) => <span className={`mission-composer__chip is-${item.state}`} key={item.key}>
      {item.uploaded?.media_type.startsWith('image/') ? <img className="mission-composer__thumb" src={previewUrl(item.uploaded.handle)} alt="" /> : null}
      <span className="mission-composer__file-info"><button type="button" className="mission-composer__file" onClick={() => onPreview(item)} disabled={item.state !== 'ready'}>{item.file.name}</button></span>
      <small>{item.state === 'uploading' ? '上传中…' : item.state === 'failed' ? item.error ?? '上传失败' : attachmentSize(item.file.size)}</small>
      {item.state === 'failed' ? <button type="button" onClick={() => onRetry(item)}>重试</button> : null}
      <button type="button" className="mission-composer__remove" aria-label={`移除 ${item.file.name}`} onClick={() => onRemove(item.key)}><CloseGlyph /></button>
    </span>)}
  </div>
}
