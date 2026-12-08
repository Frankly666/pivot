/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__MissionComposer.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:927 (data-act="wb-refresh")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import type { MessageReceiptDto } from '../../contracts/api'

/** spec-lib-25-kanban / COMPONENTS.md: task-scoped placeholder, same family as the outer cabin. */
export const TASK_COMPOSER_PLACEHOLDER = '针对此任务继续说明… @ 文件，$ 技能，/ 命令'

export interface ComposerStatusArgs {
  readonly connected: boolean
  readonly sending: boolean
  readonly error: string | null
  readonly hint: string | null
  readonly hasFailedAttachment: boolean
  readonly activeTurnId: string | null
  readonly activeTurnStatus?: 'pending' | 'processing' | null
  readonly dispatchedTurnId?: string | null
  readonly receipt: MessageReceiptDto | null
}

/**
 * One status line, in strict priority order. Specific receipt states must win over the
 * generic "another turn is running" line; otherwise an active turn hides all of them.
 * Wording is the official wording — only the priority changes here.
 */
export function composerStatusLine(args: ComposerStatusArgs): string {
  const { connected, sending, error, hint, hasFailedAttachment, activeTurnId, activeTurnStatus, dispatchedTurnId, receipt } = args
  if (sending) return '发送中…'
  if (error) return error
  if (hint) return hint
  if (!connected) return '控制面未连接，暂不可发送'
  if (hasFailedAttachment) return '有附件上传失败，可点重试'
  if (receipt) {
    if (activeTurnStatus === 'processing' && activeTurnId === receipt.turn_id) return '运行中·下一条指令将排队'
    if (receipt.status === 'pending' || (activeTurnStatus === 'pending' && activeTurnId === receipt.turn_id)) return '已排队·将在当前任务内发送'
    if (dispatchedTurnId && receipt.turn_id === dispatchedTurnId) return '已派单'
    if (receipt.status === 'aborted') return '已中止'
    if (receipt.status === 'failed') return '处理失败'
    if (receipt.status === 'done') return '已直答'
  }
  if (activeTurnId) return '运行中·下一条指令将排队'
  return ''
}
