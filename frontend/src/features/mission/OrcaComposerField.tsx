import { lazy, Suspense, type RefObject } from 'react'
import { ArrowUp, BookOpen, Clock3, Square, Upload, WifiOff } from 'lucide-react'
import { SurfacePlaceholder } from '../../ui/SurfacePlaceholder'
import { ComposerAttachmentTray } from '../../ui/ChatMedia'
import { ComposerSlashMenu, type SlashOption } from './ComposerSlashMenu'
import { ComposerTemplateMenu } from './ComposerTemplateMenu'
import type { WorkerTemplateDto } from '../../contracts/workerTemplates'
import { OrcaComposerToolbar, type ComposerControl } from './OrcaComposerToolbar'
import type { ComposerContext } from './OrcaComposer'
import type { UploadingAttachmentPreview } from '../../ui/attachmentPreview'
import type { createChatDrafts } from './chatDrafts'
import { isPlainEnterSubmit } from './keyboardIntent'
const ScheduleDialog = lazy(() => import('../schedules/ScheduleDialog'))
const ToolboxDialog = lazy(() => import('../../plugins/capabilities/ToolboxDialog'))
type DraftStore = ReturnType<typeof createChatDrafts>
export interface OrcaComposerFieldProps {
  readonly composer?: ComposerContext
  readonly state: string; readonly draft: string; readonly disabled: boolean
  readonly slashOptions: readonly SlashOption[]; readonly activeSlash: number
  readonly selectSlash: (insert: string) => void; readonly setSlashIndex: (value: number | ((value: number) => number)) => void
  readonly templateOptions?: readonly WorkerTemplateDto[]; readonly activeTemplate?: number
  readonly selectTemplate?: (template: WorkerTemplateDto) => void
  readonly setSlashDismissed: (value: boolean) => void; readonly composing: { current: boolean }
  readonly setNotice: (value?: { scope: string; text: string }) => void
  readonly dragging: boolean; readonly setDragging: (value: boolean) => void; readonly dragDepth: { current: number }
  readonly fileRef: RefObject<HTMLInputElement | null>; readonly textarea: RefObject<HTMLTextAreaElement | null>
  readonly upload: (file: File) => Promise<void>; readonly uploadFiles: (files: readonly File[]) => void
  readonly files: readonly any[]; readonly uploadingItems: readonly UploadingAttachmentPreview[]; readonly drafts: DraftStore; readonly scope: string
  readonly showOffline: boolean; readonly issue: string; readonly notice?: { scope: string; text: string }; readonly uploading: boolean; readonly stopping: boolean
  readonly intent: unknown; readonly canSchedule: boolean; readonly scheduleBlocked: boolean
  readonly schedule?: { text: string; seed: string }; readonly openSchedule: (value?: { text: string; seed: string }) => void
  readonly command: string | null; readonly canPackage: boolean; readonly workshop?: { scope: string; steps: string }; readonly openWorkshop: (value?: { scope: string; steps: string }) => void
  readonly todo?: ComposerContext['todo']; readonly inputDisabled: boolean; readonly working: boolean; readonly onStop?: () => void; readonly offline: boolean
  readonly hasContent: boolean; readonly isPrivate: boolean; readonly sendDisabled: boolean; readonly imagesOnly: boolean; readonly global: boolean
  readonly left: readonly ComposerControl[]; readonly right: readonly ComposerControl[]; readonly send: () => void; readonly stop: () => Promise<void>
}
export function OrcaComposerField(props: OrcaComposerFieldProps) {
  const { composer, state, draft, disabled, slashOptions, activeSlash, selectSlash, templateOptions = [], activeTemplate = 0, selectTemplate, setSlashIndex, setSlashDismissed, composing, setNotice,
    dragging, setDragging, dragDepth, fileRef, textarea, upload, uploadFiles, files, uploadingItems, drafts, scope, showOffline, issue, notice, uploading,
    stopping, intent, canSchedule, scheduleBlocked, schedule, openSchedule, command, canPackage, workshop, openWorkshop, todo, inputDisabled,
    working, onStop, offline, hasContent, isPrivate, sendDisabled, imagesOnly, global, left, right, send, stop } = props
  return (
    <div data-composer-field="" data-composer-state={state} className="@container/composer-field shrink-0 bg-chat-pane">
      <div className="native-chat-composer-gutter pt-2 pb-4">
        <div className="relative w-full mx-auto max-w-(--chat-content-max-width)">
          {slashOptions.length > 0 && (
            <ComposerSlashMenu
              options={slashOptions}
              activeIndex={activeSlash}
              onHover={setSlashIndex}
              onSelect={option => selectSlash(option.insert)}
            />
          )}
          {!slashOptions.length && templateOptions.length > 0 && selectTemplate && (
            <ComposerTemplateMenu
              options={templateOptions}
              activeIndex={activeTemplate}
              onHover={setSlashIndex}
              onSelect={selectTemplate}
            />
          )}
          <div data-native-chat-dock-pinned=""
            data-dragging={dragging ? 'true' : undefined}
            onPointerDown={event => {
              const target = event.target as HTMLElement | null
              if (!target || typeof target.closest !== 'function' || target.closest('button, input, textarea, select, a, [role="menu"], [role="listbox"]')) return
              event.preventDefault()
              textarea.current?.focus({ preventScroll: true })
            }}
            onDragEnter={event => {
              if (!composer || disabled || inputDisabled || !Array.from(event.dataTransfer?.types ?? []).includes('Files')) return
              event.preventDefault()
              dragDepth.current += 1
              setDragging(true)
            }}
            onDragOver={event => {
              if (!composer || disabled || inputDisabled || !Array.from(event.dataTransfer?.types ?? []).includes('Files')) return
              event.preventDefault()
              event.dataTransfer.dropEffect = 'copy'
            }}
            onDragLeave={() => {
              if (dragDepth.current <= 1) { dragDepth.current = 0; setDragging(false) }
              else dragDepth.current -= 1
            }}
            onDrop={event => {
              event.preventDefault()
              dragDepth.current = 0
              setDragging(false)
              uploadFiles(Array.from(event.dataTransfer?.files ?? []))
            }}
            className="group/composer relative border p-1.5 shadow-xs rounded-xl native-chat-composer-card border-chat-composer-border bg-chat-composer-surface [contain:paint]">
            {dragging && (
              <div className="composer-drop-scrim" aria-hidden="true">
                <span className="composer-drop-scrim__pill">
                  <Upload size={15} strokeWidth={1.6} />
                  <span>{imagesOnly ? '松开添加 PNG/JPEG 图片' : '松开即可添加为附件'}</span>
                </span>
              </div>
            )}
            <input hidden type="file" ref={fileRef} accept={imagesOnly ? 'image/png,image/jpeg,.png,.jpg,.jpeg' : '.png,.jpg,.jpeg,.txt,.md'} onChange={(event) => {
              const file = event.target.files?.[0]
              if (file) void upload(file)
              event.target.value = ''
            }} />
            {todo && <div data-todo-composer="" className="flex min-w-0 items-center justify-between gap-2 px-2 text-xs text-chat-foreground">
              <span className="truncate" title={todo.source.project ?? undefined}>待办 · {todo.source.project ?? '核对后发送'}</span>
              <button type="button" className="min-h-11 shrink-0 underline" onClick={todo.release}>返回原草稿</button>
            </div>}
            {(files.length > 0 || uploadingItems.length > 0) && (
              <ComposerAttachmentTray
                files={files}
                uploadingItems={uploadingItems}
                dailyThreadId={composer?.daily}
                onRemove={(handle) => drafts.update(scope, { files: files.filter((f) => f.handle !== handle) })}
              />
            )}
            {showOffline && <div className="pivot-warning orca-offline" role="status">
              <WifiOff aria-hidden size={14} /><span>连接中断，草稿保留</span>
              {composer?.onReconnect && <button type="button" onClick={composer.onReconnect}>重新连接</button>}
            </div>}
            {issue && <div className="pivot-warning" role="alert">{issue}</div>}
            {notice?.scope === scope && <p className="tb-command-note" role="status">{notice.text}</p>}
            {((uploading && !uploadingItems.length) || stopping) && <div className="pivot-warning" role="status">{stopping ? '正在停止…' : '正在上传…'}</div>}
            {intent !== null && <p className="tb-command-note" role="status">
              {!canSchedule ? '请在工作区快捷输入或总控对话创建计划，当前草稿保留。'
                : scheduleBlocked ? '计划不能携带附件，请先移除附件。草稿未发送。'
                  : '先核对计划，不派发任务。优先级和模型选择保留。'}
            </p>}
            {schedule && canSchedule && <Suspense fallback={<SurfacePlaceholder variant="pill" label="正在打开计划…" />}>
              <ScheduleDialog seed={schedule.seed} onClose={saved => {
                openSchedule(undefined)
                if (saved && drafts.read(scope).text === schedule.text) drafts.update(scope, { text: '' })
                requestAnimationFrame(() => textarea.current?.focus({ preventScroll: true }))
              }} />
            </Suspense>}
            {command !== null && <p className="tb-command-note" role="status">
              {canPackage ? '沉淀为技能 · 不发消息，不带附件' : '此命令仅用于全局或任务对话，当前草稿不会发送。'}
            </p>}
            {composer && canPackage && workshop?.scope === scope && <Suspense fallback={<SurfacePlaceholder variant="pill" label="正在打开工具箱…" />}>
              <ToolboxDialog api={composer.transport} start="command" steps={workshop.steps} onClose={() => {
                openWorkshop(undefined)
                requestAnimationFrame(() => textarea.current?.focus({ preventScroll: true }))
              }} />
            </Suspense>}
            <div className="orca-entry">
              <div className="group/suggestion relative orca-text">
                <textarea ref={textarea} rows={1} value={draft} data-native-chat-composer-input=""
                  disabled={inputDisabled}
                  aria-disabled={inputDisabled || undefined}
                  aria-busy={uploading || undefined}
                  onChange={(event) => {
                    if (inputDisabled) return
                    setNotice(undefined); drafts.update(scope, { text: event.target.value, error: '' })
                  }}
                  onCompositionStart={() => { composing.current = true }}
                  onCompositionEnd={() => { composing.current = false }}
                  onBlur={() => { composing.current = false }}
                  onPaste={event => {
                    const pasted = Array.from(event.clipboardData?.files ?? []).filter(file => file.size > 0)
                    if (!pasted.length || !composer || disabled || inputDisabled) return
                    event.preventDefault()
                    uploadFiles(pasted)
                  }}
                  onKeyDown={(event) => {
                    if (disabled || inputDisabled) return
                    if (slashOptions.length > 0 && !event.nativeEvent.isComposing && !composing.current) {
                      if (event.key === 'ArrowDown') { event.preventDefault(); setSlashIndex((activeSlash + 1) % slashOptions.length); return }
                      if (event.key === 'ArrowUp') { event.preventDefault(); setSlashIndex((activeSlash + slashOptions.length - 1) % slashOptions.length); return }
                      if (event.key === 'Tab') { event.preventDefault(); selectSlash(slashOptions[activeSlash]!.insert); return }
                      if (event.key === 'Escape') { event.preventDefault(); setSlashDismissed(true); return }
                      if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); selectSlash(slashOptions[activeSlash]!.insert); return }
                    }
                    if (!slashOptions.length && templateOptions.length > 0 && selectTemplate && !event.nativeEvent.isComposing && !composing.current) {
                      if (event.key === 'ArrowDown') { event.preventDefault(); setSlashIndex((activeTemplate + 1) % templateOptions.length); return }
                      if (event.key === 'ArrowUp') { event.preventDefault(); setSlashIndex((activeTemplate + templateOptions.length - 1) % templateOptions.length); return }
                      if (event.key === 'Tab') { event.preventDefault(); selectTemplate(templateOptions[activeTemplate]!); return }
                      if (event.key === 'Escape') { event.preventDefault(); setSlashDismissed(true); return }
                      if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); selectTemplate(templateOptions[activeTemplate]!); return }
                    }
                    if (composer?.daily && working && onStop && event.key === 'Escape' && !slashOptions.length && !event.nativeEvent.isComposing && !composing.current && !event.defaultPrevented) {
                      event.preventDefault()
                      void stop()
                      return
                    }
                    if (isPlainEnterSubmit({
                      key: event.key,
                      shiftKey: event.shiftKey,
                      repeat: event.repeat,
                      isComposing: event.nativeEvent.isComposing,
                      composing: composing.current,
                      keyCode: event.keyCode || event.nativeEvent.keyCode,
                    })) {
                      event.preventDefault()
                      void send()
                    }
                  }}
                  aria-label={composer?.modeAriaLabel ?? (composer?.daily ? '输入问题' : global ? '发起对话' : '追问任务')} placeholder={composer?.modePlaceholder ?? (composer?.daily ? (imagesOnly ? '输入问题，或拖入 PNG/JPEG 图片…' : '输入问题，或拖入资料…') : global ? '描述目标，键入 @ 选模板、/ 用命令，或拖入资料…' : '补充要求或追问结果…')}
                  className="w-full bg-transparent px-2 py-1 text-sm outline-none min-h-12 max-h-[calc(8lh+0.5rem)] text-chat-foreground-strong placeholder:text-chat-foreground-faint overflow-y-auto scrollbar-sleek resize-none" />
              </div>
              <div className="orca-controls flex flex-wrap items-center gap-2 pt-0.5">
                <OrcaComposerToolbar left={left} right={right}
                  primary={
                    <div className="composer-actions">
                      {working && onStop && <button type="button" data-native-chat-critical-action="stop"
                        aria-label="停止当前回合" title="停止当前回合" aria-busy={stopping} disabled={offline || stopping} onClick={() => void stop()}>
                        <Square aria-hidden size={11} fill="currentColor" />
                      </button>}
                      {!(working && onStop && !hasContent && command === null && intent === null) && <button type="button" aria-label={isPrivate ? '核对私有草稿' : intent !== null ? '预览定时计划' : command === null ? '发送' : '沉淀为技能'}
                        data-skill-command={command === null ? undefined : ''} disabled={intent !== null ? scheduleBlocked : command === null ? sendDisabled : !canPackage}
                        onMouseDown={event => event.preventDefault()} onClick={event => { if (!(event.detail > 1)) void send() }}>
                        {intent !== null ? <Clock3 aria-hidden size={16} strokeWidth={1.75} /> : command === null ? <ArrowUp aria-hidden size={17} strokeWidth={2} /> : <BookOpen aria-hidden size={16} strokeWidth={1.75} />}
                      </button>}
                    </div>
                  } />
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
