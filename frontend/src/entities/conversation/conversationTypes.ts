import type { MessageDto, MessageReceiptDto } from '../../contracts/api'
import type { DailyLiveStatus } from '../../contracts/daily'

export type ConversationScope =
  | { readonly kind: 'global' }
  | { readonly kind: 'task'; readonly taskId: string }
  | { readonly kind: 'daily'; readonly threadId: string }

export interface ConversationOutboxEntry<TRequest> {
  readonly key: string
  readonly request: TRequest
  readonly state: 'pending' | 'accepted' | 'failed'
  readonly receipt?: MessageReceiptDto
  readonly error?: string
}

export interface ConversationStreamState {
  readonly turnId: string
  readonly text: string
}

export interface ConversationSessionState<TRequest = unknown> {
  readonly scope: ConversationScope
  readonly messages: readonly MessageDto[]
  readonly outbox: readonly ConversationOutboxEntry<TRequest>[]
  readonly stream: ConversationStreamState | null
  readonly liveStatus: DailyLiveStatus | null
  readonly offline: boolean
  readonly activeTurnId: string | null
  readonly activeTurnStatus: MessageDto['status'] | null
  readonly lastTurnStatus: { readonly turnId: string; readonly status: MessageDto['status'] } | null
}

export type ConversationAction<TRequest = unknown> =
  | { readonly type: 'HISTORY_MERGED'; readonly messages: readonly MessageDto[] }
  | { readonly type: 'OUTBOX_ENQUEUED'; readonly entry: ConversationOutboxEntry<TRequest> }
  | { readonly type: 'OUTBOX_ACCEPTED'; readonly key: string; readonly receipt?: MessageReceiptDto }
  | { readonly type: 'OUTBOX_FAILED'; readonly key: string; readonly error: string }
  | { readonly type: 'OUTBOX_REMOVED'; readonly key: string }
  | { readonly type: 'OUTBOX_PRUNED'; readonly keys: readonly string[] }
  | { readonly type: 'STREAM_DELTA'; readonly turnId: string; readonly text: string }
  | { readonly type: 'LIVE_STATUS'; readonly status: DailyLiveStatus | null }
  | { readonly type: 'OFFLINE_CHANGED'; readonly offline: boolean }
  | { readonly type: 'RESET'; readonly state?: Partial<ConversationSessionState<TRequest>> }
