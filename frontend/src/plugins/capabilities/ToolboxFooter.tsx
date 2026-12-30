import { ArrowLeft, Check, Download, LockKeyhole } from 'lucide-react'
import type { ToolboxDraft } from '../../contracts/toolbox'

type Stage = 'edit' | 'preview' | 'library' | 'saved' | 'publish' | 'published'
export function ToolboxFooter({ stage, sheet, skill, busy, hasContent, approved, entry, showList, onClose, onGo, onDownload, onDownloadSource, onPreview, onSave, onPublish }: {
  readonly stage: Stage; readonly sheet: boolean; readonly skill: boolean; readonly busy: boolean; readonly hasContent: boolean; readonly approved: boolean
  readonly entry?: ToolboxDraft; readonly showList: boolean; readonly onClose: () => void; readonly onGo: (stage: Stage) => void
  readonly onDownload: (content: string) => void; readonly onDownloadSource: () => void; readonly onPreview: () => void; readonly onSave: (entry: ToolboxDraft) => void; readonly onPublish: (entry: ToolboxDraft) => void
}) {
  return <footer>
    {stage === 'edit' && <>{skill && !sheet && <button type="button" className="p2p-btn" disabled={busy || !hasContent} onClick={onDownloadSource}><Download size={16} aria-hidden />下载 SKILL.md</button>}
      <button type="button" className="p2p-btn p2p-btn--primary tb-primary" data-toolbox-action="preview" disabled={busy || !hasContent} onClick={onPreview}>预览草稿</button></>}
    {stage === 'preview' && entry && <><button type="button" className="p2p-btn" disabled={busy} onClick={() => onGo('edit')}>{!sheet && <ArrowLeft size={16} aria-hidden />}修改</button>
      <button type="button" className="p2p-btn p2p-btn--primary tb-primary" data-toolbox-action="save" disabled={busy || !approved} onClick={() => onSave(entry)}>{sheet ? '保存为 Skill 草稿' : <><LockKeyhole size={16} aria-hidden />保存私有草稿</>}</button></>}
    {stage === 'saved' && sheet && <button type="button" className="p2p-btn p2p-btn--primary tb-primary" onClick={onClose}>完成</button>}
    {stage === 'saved' && entry && !sheet && <>{showList && <button type="button" className="p2p-btn" onClick={() => onGo('library')}>返回列表</button>}{entry.kind === 'skill' && <>
      <button type="button" className="p2p-btn" onClick={() => onDownload(entry.content)}>下载 SKILL.md</button><button type="button" className="p2p-btn" data-toolbox-action="publish" onClick={() => onGo('publish')}>加入工作区…</button></>}</>}
    {stage === 'publish' && entry && <><button type="button" className="p2p-btn" disabled={busy} onClick={() => onGo('saved')}>返回</button>
      <button type="button" className="p2p-btn p2p-btn--primary tb-primary" data-toolbox-action="confirm-publish" disabled={busy || !approved} onClick={() => onPublish(entry)}>确认加入 · 保持停用</button></>}
    {stage === 'published' && <button type="button" className="p2p-btn p2p-btn--primary tb-primary" onClick={onClose}><Check size={16} aria-hidden />完成</button>}
  </footer>
}
