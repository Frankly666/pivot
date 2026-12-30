export type Phase = 'submitting' | 'download' | 'verify' | 'drain' | 'restart' | 'validate' | 'installed' | 'rolled_back' | 'failed' | 'cancelled' | 'uncertain'
export interface Operation { operation_id: string; revision: number; phase: Phase; target_build: string; current_build: string; received_bytes: number | null; signed_total_bytes: number | null; reason?: string | null }
type Identity = { version: string; build_id: string }
export interface View { current: Identity | null; target: Identity | null; state: 'unconfigured' | 'unchecked' | 'current' | 'available' | 'blocked'; valid_until: string | null; managed: true; operation: Operation | null; notes: Record<string, readonly string[]> | null; findings: readonly { code: string; plugin: string | null }[]; confirmation?: string | null }
export type Confirmation = { nonce: string; build: string; until: string }
export type ReleaseUi = { view: View | null; available: boolean; confirmation: Confirmation | null }

const PHASE: Record<Phase, string> = { submitting: '正在重新核对版本', download: '下载中', verify: '正在验签与核对文件', drain: '等待正在执行的任务完成', restart: '正在切换服务器版本', validate: '正在验证新版本', installed: '新版本已就绪', rolled_back: '更新未成功，旧版本已恢复', failed: '更新未完成，未切换版本', cancelled: '更新已取消，未切换版本', uncertain: '暂不能确认当前版本。请联系维护者，不要重复提交。' }
const FAILED: Readonly<Record<string, string>> = { release_recheck_failed: '无法重新核实此版本，请重新检查更新。', release_verification_failed: '下载或验签未通过，请重新检查后再试。', controller_busy: '更新暂时无法启动，请稍后重试。', interrupted: '更新过程已中断，请重新检查。' }
const ROLLED_BACK: Readonly<Record<string, string>> = { handoff_or_candidate_not_ready: '新版本未能安全接管。', interrupted_before_activation: '切换在新版接收写入前中断。', interrupted: '更新过程已中断。' }
const UNCERTAIN: Readonly<Record<string, string>> = { activation_unconfirmed: '未能确认新版本的切换结果。', recovery_unconfirmed: '未能确认服务是否恢复。', interrupted: '更新中断后，未能确认服务状态。' }
export const FINDING: Readonly<Record<string, string>> = { migration_required: '数据库或 Worker 协议有变化，不能在这里自动更新。', release_base_incompatible: '目标版本与当前运行环境不兼容。', notes_unverified: '更新说明未通过核对。', compatibility_unknown: '插件兼容性未核实。', plugin_inventory_unknown: '未能确认现有插件清单或历史插件归档能在重启后恢复。', plugin_builtin_collision: '现有插件与目标内置插件重名。', plugin_api_unsupported: '目标不支持这个插件接口。', plugin_runner_unsupported: '目标不支持这个插件执行器。', plugin_renderer_unsupported: '目标不支持这个插件界面。', plugin_followup_missing: '目标缺少这个插件依赖。', platform_incompatible: '目标系统或更新器协议不匹配。', release_files_incomplete: '目标版本缺少必需运行文件。', release_identity_conflict: '发布编号与本实例记录不一致。' }
const build = (v: unknown): v is string => typeof v === 'string' && /^[0-9a-f]{40}$/.test(v)
export const updateToken = (v: unknown): v is string => typeof v === 'string' && /^[A-Za-z0-9_-]{16,100}$/.test(v)
const nullableText = (v: unknown) => v === null || typeof v === 'string'
const count = (v: unknown) => v === null || (typeof v === 'number' && Number.isSafeInteger(v) && v >= 0)
const identity = (v: Identity | null) => v === null || (!!v && build(v.build_id) && typeof v.version === 'string' && /^\d+\.\d+\.\d+$/.test(v.version))

export function parseReleaseView(data: unknown): View | null {
  if (!data || typeof data !== 'object') return null
  const v = data as View
  if (v.managed !== true || !['unconfigured', 'unchecked', 'current', 'available', 'blocked'].includes(v.state) || !identity(v.current) || !identity(v.target) || !nullableText(v.valid_until) || (v.valid_until !== null && !Number.isFinite(Date.parse(v.valid_until))) || (v.state === 'available' && (!v.current || !v.target || !v.valid_until)) || !Array.isArray(v.findings) || v.findings.some(item => !item || typeof item.code !== 'string' || !Object.hasOwn(FINDING, item.code) || !nullableText(item.plugin)) || (v.state === 'available' && v.findings.length > 0) || (v.confirmation != null && (v.state !== 'available' || !updateToken(v.confirmation)))) return null
  const op = v.operation
  if (op !== null && (!op || typeof op !== 'object' || !updateToken(op.operation_id) || typeof op.phase !== 'string' || !Object.hasOwn(PHASE, op.phase) || !Number.isSafeInteger(op.revision) || op.revision < 1 || !build(op.current_build) || !build(op.target_build) || !count(op.received_bytes) || !count(op.signed_total_bytes) || (op.reason !== undefined && !nullableText(op.reason)))) return null
  const notes = v.notes
  if (notes !== null && (!notes || typeof notes !== 'object' || Array.isArray(notes) || !['features', 'improvements', 'fixes'].every(group => Array.isArray(notes[group]) && notes[group].every(line => typeof line === 'string')))) return null
  return v
}
export const updating = (phase?: Phase) => phase !== undefined && ['submitting', 'download', 'verify', 'drain', 'restart', 'validate'].includes(phase)
export interface RailUpdateEntry { readonly version: string; readonly label: string }
export function railUpdateEntry(snapshot: { available: boolean; view: View | null }, wallNow = Date.now()): RailUpdateEntry | null {
  const view = snapshot.view, target = view?.target
  if (!snapshot.available || !view || !view.managed || view.state !== 'available' || !target || !view.valid_until || !(Date.parse(view.valid_until) > wallNow)) return null
  const phase = view.operation?.phase
  return phase && (updating(phase) || phase === 'uncertain') ? null : { version: target.version, label: '可更新至 v' + target.version }
}
export const offlineRelease = (previous: ReleaseUi): ReleaseUi => previous.available || previous.confirmation ? { ...previous, available: false, confirmation: null } : previous
export function reserveReleaseReload(storage: Pick<Storage, 'getItem' | 'setItem'>, operationId: string) {
  if (!updateToken(operationId)) return false
  const key = 'pivot.release-reloaded:' + operationId
  try { if (storage.getItem(key) !== null) return false; storage.setItem(key, '1'); return storage.getItem(key) === '1' } catch { return false }
}
export function acceptReleaseView(previous: ReleaseUi, next: View, newConfirmation?: Confirmation): ReleaseUi {
  const before = previous.view?.operation, after = next.operation
  if (before && after && before.operation_id === after.operation_id && (before.revision > after.revision || before.target_build !== after.target_build || before.current_build !== after.current_build || (before.revision === after.revision && (before.phase !== after.phase || before.received_bytes !== after.received_bytes || before.signed_total_bytes !== after.signed_total_bytes || (before.reason ?? null) !== (after.reason ?? null))))) return offlineRelease(previous)
  const confirmation = newConfirmation ?? previous.confirmation
  return { view: next, available: true, confirmation: confirmation && next.state === 'available' && next.target?.build_id === confirmation.build && next.valid_until === confirmation.until && !updating(after?.phase) && after?.phase !== 'uncertain' ? confirmation : null }
}
const reasonText = (reasons: Readonly<Record<string, string>>, reason?: string | null) => reason && Object.hasOwn(reasons, reason) ? '。' + reasons[reason] : ''
export function updateFeedback(operation: Operation | null | undefined, online: boolean, serverBuild: unknown, compiledBuild: unknown, documentBuild: unknown) {
  if (!online || !operation) return { text: null, reload: false }
  const phase = operation.phase
  if (phase === 'installed' || phase === 'rolled_back') {
    const expected = phase === 'installed' ? operation.target_build : operation.current_build
    if (build(serverBuild) && serverBuild === expected && compiledBuild === expected && documentBuild === expected) return { text: PHASE[phase] + (phase === 'rolled_back' ? reasonText(ROLLED_BACK, operation.reason) : ''), reload: false }
    return { text: '仍在核对网页与服务版本。若页面未自动切换，请刷新当前页面。', reload: build(serverBuild) && serverBuild === expected && build(compiledBuild) && compiledBuild !== expected }
  }
  if (phase === 'failed') return { text: PHASE.failed + reasonText(FAILED, operation.reason), reload: false }
  if (phase === 'uncertain') return { text: (operation.reason && Object.hasOwn(UNCERTAIN, operation.reason) ? UNCERTAIN[operation.reason] + ' ' : '') + PHASE.uncertain, reload: false }
  return { text: PHASE[phase], reload: false }
}
