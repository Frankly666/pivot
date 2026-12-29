import './WorkerModel.css'
import { useMemo } from 'react'
import { buildModelOptions, modelBrandKey } from '../settings/modelOptionGroups'
import { ModelBrandIcon } from '../settings/GroupedModelSelect'
import { shortModelId, type ComposerModelView } from './composerModels'
import { ModelPickerMenuItem, ModelPickerPrimitive } from './ModelPicker'
import { workerModels } from './workerModelPolicy'

export interface WorkerChoice {
  current: string
  saved: string
  catalog: ComposerModelView
  busy: boolean
  unavailable: boolean
  error: string
  change: (value: string) => void
  save: (value: string) => Promise<void>
}

/** Super Agent only. Picking a model and writing a lasting preference are
 * deliberately separate actions; neither changes the main conversation model. */
export function WorkerModel({ choice, offline }: { choice: WorkerChoice; offline?: boolean }) {
  const { current, saved, catalog, busy, unavailable, error, change, save } = choice
  const options = workerModels(catalog)
  const grouped = useMemo(() => buildModelOptions(options), [options])
  const knownDefault = options.find(id => id === saved)
  const disabled = offline || busy

  const selected = unavailable ? '不可用' : current ? shortModelId(current) : knownDefault ? shortModelId(knownDefault) : '跟随默认'
  const scope = current ? '本次' : knownDefault ? '默认' : 'Worker'
  const reason = !options.length ? catalog.notice || '目录中没有支持的执行模型。' : null
  const saveCurrent = !unavailable && current && current !== saved
  const rawActive = current || knownDefault || ''
  return <ModelPickerPrimitive
    role="worker"
    value={current}
    options={grouped}
    defaultModel={knownDefault}
    onChange={change}
    trigger={<><ModelBrandIcon iconKey={rawActive ? modelBrandKey(rawActive) : null} size={14} fallbackSuperAgent /><span className="worker-scope">{scope}</span><span className="worker-selection">{busy ? '保存中…' : selected}</span></>}
    triggerLabel={`任务执行模型，${scope}${busy ? '保存中…' : selected}`}
    triggerTitle={`Worker 模型 · ${scope}：${selected}，仅用于新建任务`}
    menuLabel="执行模型"
    menuAriaLabel="Worker 模型"
    menuDescription="仅用于本次新建任务"
    searchLabel="搜索模型"
    markDefault={false}
    collisionBoundary="[data-orca-chat-panel]"
    disabled={disabled}
    catalogNotice={reason}
    status={<>{error && <p role="status">{error}</p>}{saved && !knownDefault && <p role="status">已存默认模型未通过当前目录验证。</p>}</>}
    footer={saveCurrent ? <ModelPickerMenuItem onSelect={() => void save(current)}>设为后续默认</ModelPickerMenuItem>
      : saved ? <ModelPickerMenuItem onSelect={() => void save('')}>清除已设默认</ModelPickerMenuItem>
        : <p>选定模型后，可再次打开设为后续默认。</p>}
  />
}
