/* 主脑/工作机选模：只读已验证的实时模型目录，不读偏好里的 model.available.*。 */
import type { ModelCatalogDto, SettingsDto } from '../../contracts/api'

export type PickerKind = 'main' | 'worker'
export type ComposerModelView = {
  readonly models: readonly { readonly id: string; readonly image_input: boolean; readonly max_input_tokens: number | null }[]
  readonly notice: string | null
  readonly state: ModelCatalogDto['state']
}

export const DEFAULT_MODEL_ID = 'workbuddy/hy4std'
const MAIN_KEY = 'model.main'
const WORKER_KEY = 'model.worker'

const STATE_NOTICE: Record<ModelCatalogDto['state'], string> = {
  unverified: '模型目录未验证，请打开主脑模型工作台或刷新目录。',
  empty: '模型目录为空，请在官方工作台配置后刷新目录。',
  timeout: '模型目录刷新超时，请稍后重试。',
  unavailable: '模型目录暂不可用，请稍后重试。',
  verified: '',
}

/** settings.model 是主脑唯一真实来源；偏好键只作旧按钮标签的兜底。 */
export function selectedModel(kind: PickerKind, settings: SettingsDto | null | undefined, preferences: Readonly<Record<string, string>>): string {
  if (kind === 'main') return settings ? settings.model ?? '' : preferences[MAIN_KEY] ?? ''
  return preferences[WORKER_KEY] ?? ''
}

export function shortModelId(id: string): string {
  return id.split('/').pop() ?? id
}

/** 目录状态与列表：无 settings 视为未加载，绝不回退到偏好列表。 */
export function composerModelView(settings: SettingsDto | null | undefined): ComposerModelView {
  const catalog = settings?.model_catalog
  if (!catalog) return { models: [], notice: '正在读取模型目录…', state: 'unverified' }
  if (catalog.state !== 'verified') return { models: [], notice: STATE_NOTICE[catalog.state], state: catalog.state }
  return { models: catalog.models, notice: catalog.models.length ? null : '暂无可选模型', state: catalog.state }
}

/** 快速搜索：对目录中的模型 id 做大小写无关的包含匹配。 */
export function filterComposerModels(models: ComposerModelView['models'], query: string): ComposerModelView['models'] {
  const needle = query.trim().toLowerCase()
  if (!needle) return models
  return models.filter((model) => model.id.toLowerCase().includes(needle))
}

/** 已选 / 默认标记；默认仅指当前默认的 Hy4 模型。 */
export function modelMarker(id: string, current: string): string {
  const markers: string[] = []
  if (current === id) markers.push('已选')
  if (id === DEFAULT_MODEL_ID) markers.push('默认')
  return markers.length ? ` · ${markers.join(' · ')}` : ''
}

/** 主脑走 PUT /user/settings {model}；工作机暂用偏好键 model.worker。 */
export function persistModelChoice(kind: PickerKind, id: string, dispatch: {
  readonly saveModel: (model: string) => Promise<void>
  readonly savePreference: (key: string, value: string | null) => Promise<void>
} | undefined, onError: (message: string) => void): void {
  if (!dispatch) return
  const request = kind === 'main'
    ? dispatch.saveModel(id).then(() => dispatch.savePreference(MAIN_KEY, id).catch(() => undefined))
    : dispatch.savePreference(WORKER_KEY, id)
  void request.catch(() => onError(kind === 'main' ? '主脑模型保存失败；请刷新目录后选择已验证的模型。' : '工作机模型保存失败，请稍后重试。'))
}
