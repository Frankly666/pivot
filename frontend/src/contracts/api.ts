/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-contracts__api.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:144 (data-act="set")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Generated-style contract types matching OpenAPI + 6 SSE events (03 §6, §6.2). */

export type WorkItemState = 'queued' | 'working' | 'waiting' | 'done' | 'failed' | 'cancelled'
export type GateKind = 'approval' | 'clarify' | 'review'
export type DecisionChoice = 'approve' | 'reject' | 'answer' | 'accept' | 'rework'

export interface ArtifactDto {
  readonly kind: string
  readonly uri: string
  readonly sha256: string
  readonly title: string
  readonly size?: number
}

export interface MessageDto {
  readonly id: string
  readonly session_id: string
  readonly channel: string
  readonly client_message_id: string
  /** `reasoning` is a real `message` SSE frame (the kernel's six SSE kinds),
   * not a stored message: a main-brain turn's `thinking_delta` or one worker
   * `type=thinking` frame. Absent from the snapshot when the provider gave no thinking. */
  readonly role: 'user' | 'assistant' | 'reasoning'
  readonly text: string
  /** The provider's real thinking is the FIRST block of an assistant message:
   * `{"kind":"reasoning","text":...,"duration_ms":...}`. `duration_ms` is absent
   * or null when upstream reported no span; never derive one from a local clock. */
  readonly blocks: readonly Record<string, unknown>[]
  readonly status: 'pending' | 'processing' | 'done' | 'failed' | 'aborted'
  readonly turn_id: string | null
  /** A worker thinking SSE frame carries its task binding (`turn_id` is null).
   * One row per (task_id, event id); snapshot assistant messages never carry it. */
  readonly task_id?: string | null
  readonly created_at: string
}

/** Kernel `_reasoning_block` / `event_reasoning_fields`: the only accepted
 * thinking shape. `duration_ms` is the provider's span or absent/null. */
export interface ReasoningBlockDto {
  readonly kind: 'reasoning'
  readonly text: string
  readonly duration_ms?: number | null
}

export interface AttachmentDto {
  readonly handle: string
  readonly title: string
  readonly media_type: 'image/png' | 'image/jpeg' | 'text/plain' | 'text/markdown'
  readonly size: number
}

export interface MessageSubmissionDto {
  readonly client_message_id: string
  readonly text: string
  readonly task_ref: string | null
  readonly attachments: readonly { readonly handle: string }[]
}

export interface MessageReceiptDto {
  readonly message_id: string
  readonly session_id: string
  readonly client_message_id: string
  readonly turn_id: string
  readonly status: 'pending' | 'processing' | 'done' | 'failed' | 'aborted'
  readonly duplicate: boolean
}

export interface WorkItemDto {
  readonly id: string
  readonly session_id: string
  readonly state: WorkItemState
  readonly plugin: string
  readonly access: 'readonly' | 'worktree' | 'external'
  readonly repo: string | null
  readonly priority: number
  readonly goal: string
  readonly latest_result: string | null
  readonly blocker: string | null
  readonly next_action: string | null
  readonly artifacts: readonly ArtifactDto[]
  readonly iteration: number
  readonly parent_task_id: string | null
  readonly after_task_id: string | null
  readonly created_at: string
  readonly updated_at: string
  /** Kernel-provided actions (M2-0). Absent until then; the frontend projects them from gates/artifacts. */
  readonly actions?: readonly CardAction[]
  /* P0 read-model additions (Kernel Implementer, same branch). Optional until the
   * kernel's TaskView emits them: the frontend only ever reads the same-named JSON. */
  /** Ledger `Task.created_by_turn` — anchors a dispatch branch to a conversation turn. */
  readonly created_by_turn?: string | null
  /** Active Job / Worker projection for the dispatch branch's status and duration. */
  readonly active_job?: {
    readonly job_id: string
    readonly job_state: string
    readonly worker_id: string | null
    readonly worker_name: string | null
    readonly executor: string | null
    readonly started_at: string | null
    readonly completed_at: string | null
    readonly attempts: number
    readonly fencing_token: number
  } | null
}

export interface GateDto {
  readonly id: string
  readonly session_id: string
  readonly task_id: string | null
  readonly kind: GateKind
  readonly payload: Readonly<Record<string, unknown>>
  readonly state: string
  readonly expires_at: string | null
  readonly resolved_by: string | null
  readonly created_at: string
}

/** One ledger event of a task (`GET /user/tasks/{id}`); `kind` is the raw ledger value. */
export interface TaskEventDto {
  readonly id: string
  readonly kind: string
  readonly summary: string
  readonly actor: string
  readonly occurred_at: string
  /** Optional DiffStat fields from ledger events.detail; absent when producer did not supply them. */
  readonly path?: string | null
  readonly additions?: number | null
  readonly deletions?: number | null
  /** Real worker `type=thinking` text on a `kind == 'progress'` event
   * (`EventView.kind` stays the original event kind); null when this event
   * carries no thinking, so no placeholder row is drawn. */
  readonly thinking?: string | null
  /** Provider-reported span; null when upstream gave text but no duration. */
  readonly thinking_duration_ms?: number | null
}

export interface TaskDetailDto {
  readonly task: WorkItemDto
  readonly events: readonly TaskEventDto[]
  readonly gates: readonly GateDto[]
}

export interface WorkerNodeDto {
  readonly id: string
  readonly name: string
  readonly labels: Readonly<Record<string, unknown>>
  readonly capacity: number
  readonly revoked: boolean
  readonly paused: boolean
  readonly last_seen_at: string | null
}

export interface PluginCatalogDto {
  readonly name: string
  readonly version: string
  readonly summary: string
  readonly when_to_use: string
  readonly requires: readonly string[]
  readonly access: string
  readonly executor: string
  readonly outputs: readonly string[]
  readonly renderer: string
}

export interface SnapshotDto {
  readonly session_id: string
  readonly active_turn: { readonly turn_id: string; readonly status: 'pending' | 'processing'; readonly message_id: string } | null
  readonly paused: boolean
  readonly messages: readonly MessageDto[]
  readonly tasks: readonly WorkItemDto[]
  readonly gates: readonly GateDto[]
  readonly preferences: Readonly<Record<string, string>>
  readonly workers: readonly WorkerNodeDto[]
  readonly plugins: readonly PluginCatalogDto[]
}

export interface UiSchemaItem {
  readonly key: string
  readonly schema: Readonly<{
    title?: string
    description?: string
    type?: 'string' | 'boolean' | 'number'
    enum?: readonly string[]
  }>
}

export type CatalogState = 'unverified' | 'verified' | 'empty' | 'timeout' | 'unavailable'

export interface ModelCatalogDto {
  readonly state: CatalogState
  readonly models: readonly { readonly id: string; readonly image_input: boolean; readonly max_input_tokens: number | null }[]
  readonly checked_at: string | null
  readonly message: string
}

export interface ConsoleDto {
  readonly embed_url: string | null
  readonly open_url: string | null
  readonly state: 'unconfigured' | 'blocked' | 'ready'
  readonly message: string
}

export interface SettingsDto {
  readonly paused: boolean
  readonly model: string | null
  readonly model_catalog: ModelCatalogDto
  readonly model_console: ConsoleDto
  readonly ui_schema: readonly UiSchemaItem[]
  readonly channels: readonly Readonly<{ name: string; addr?: string; status?: string }>[]
}

export type SseEventKind = 'message' | 'task' | 'gate' | 'turn' | 'runtime' | 'heartbeat'

/** worker 工具类档案：`GET/PUT /user/executor-profiles` 的 JSON 形状。 */
export interface ExecutorProfileDto {
  readonly model: string
  readonly fallback_model: string
  readonly allowed_access: readonly string[]
  readonly max_concurrent: number
  readonly timeout_s: number
  readonly effort: string
  readonly heartbeat_interval_s: number
  readonly enabled: boolean
  readonly updated_at?: string
}

export type ExecutorProfileRequest = Omit<ExecutorProfileDto, 'updated_at'>

export interface ExecutorProfilesDto {
  readonly known_classes: readonly string[]
  readonly profiles: Readonly<Record<string, ExecutorProfileDto>>
}


/** 本机一键：`POST /user/executor-local-setup`；失败时才带可复制 command 回落。 */
export interface LocalSetupStepDto {
  readonly cmd: string
  readonly ok: boolean
  readonly stderr_excerpt?: string
}

export interface LocalSetupResultDto {
  readonly ok: boolean
  readonly classes: readonly string[]
  readonly models: Readonly<Record<string, string>>
  readonly steps: readonly LocalSetupStepDto[]
  readonly error?: string | null
  readonly command?: string | null
}

/** 一次性接入码创建结果；`command` / `prompt` 由服务端渲染，界面只复制。 */
export interface JoinCodeCreatedDto {
  readonly code_id: string
  readonly join_code: string
  readonly expires_at: string
  readonly uses: number
  readonly ttl_s: number
  readonly command: string
  readonly prompt: string
  readonly package_sha256: string
  readonly classes: readonly string[]
}

export interface JoinCodeViewDto {
  readonly code_id: string
  readonly created_at: string
  readonly expires_at: string
  readonly remaining: number
  readonly note: string
  readonly classes: readonly string[]
}

export interface JoinCodeRevokeDto {
  readonly code_id: string
  readonly revoked: boolean
}

/** One Job→Worker pairing behind a task; the only source for the takeover chooser. */
export interface WalkerDto {
  readonly job_id: string
  readonly worker_id: string | null
  readonly worker_name: string | null
  readonly executor: string
  readonly state: string
  readonly iteration: number
  readonly access: WorkItemDto['access']
  readonly readonly_only: boolean
  readonly takeover_ready: boolean
  readonly reason?: string | null
}

/** Short-lived bypass interactive session (same workspace, NOT a live -p attach). */
export interface TerminalSessionDto {
  readonly terminal_id: string
  readonly ws_url: string
  readonly expires_at: string
}

/**
 * Generic card action (M2-0 shape). The frontend renders by `kind` only and never interprets
 * labels or ids; the kernel may attach `actions` to a task later, until then they are projected.
 */
export type CardActionKind = 'link' | 'command' | 'followup' | 'sheet'
export type CardActionTone = 'primary' | 'default' | 'danger'

export interface CardActionInput {
  readonly placeholder: string
  readonly required: boolean
}

export interface CardAction {
  readonly id: string
  readonly kind: CardActionKind
  readonly label: string
  readonly tone: CardActionTone
  readonly input?: CardActionInput
  readonly confirm?: string
  readonly href?: string
}

/** What the action acts on; transitional projection binds these from existing task/gate data. */
export interface CardActionContext {
  readonly taskId: string | null
  readonly gateId: string | null
  readonly decision?: DecisionChoice
}

export interface CardActionRequest {
  readonly action: CardAction
  readonly context: CardActionContext
  readonly commandId: string
  readonly text?: string
}
