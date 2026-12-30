import { useEffect, useMemo, useRef, useState } from 'react'
import { isRestrictedCloud } from '../../lib/cloud'
import { onlineReadyAgents } from '../shell/DesktopStatusBar'
import { composerModelView } from './composerModels'
import { workerOverride } from './workerModelPolicy'
import { createChatDrafts } from './chatDrafts'
import { readSharedGlobalDraft, subscribeGlobalSeed, subscribeSharedGlobalDraft, takeGlobalSeed, writeSharedGlobalDraft } from './globalDispatch'
import type { ConsoleState } from '../../lib/store'
import type { BoardTodos } from './useBoardTodos'
import type { WorkItemDto } from '../../contracts/api'
import type { WorkerTemplateDto } from '../../contracts/workerTemplates'
import type { KernelTransport } from '../../lib/transport'
import type { WorkerChoice } from './WorkerModel'

export function useGlobalChatModel({ state, selectedItem, savePreference, todos, transport }: {
  readonly state: ConsoleState
  readonly selectedItem: WorkItemDto | null
  readonly savePreference?: (key: string, value: string | null) => Promise<void>
  readonly todos?: BoardTodos
  readonly transport?: KernelTransport
}) {
  const [drafts] = useState(createChatDrafts)
  const [saving, setSaving] = useState(false)
  const [globalModel, setGlobalModel] = useState('')
  const [globalError, setGlobalError] = useState('')
  const [selectedExecutor, setSelectedExecutor] = useState('')
  const [selectedTemplate, setSelectedTemplate] = useState('')
  const [workerTemplates, setWorkerTemplates] = useState<readonly WorkerTemplateDto[]>([])
  const mounted = useRef(true)
  const todo = !selectedItem ? todos?.composer : undefined
  const selectedModel = todo?.model ?? globalModel
  const catalog = composerModelView(state.settings)
  const explicitModel = isRestrictedCloud() ? undefined : workerOverride(selectedItem?.id, selectedModel, catalog)
  const readyAgents = useMemo(() => onlineReadyAgents(state.workers, Date.now()), [state.workers])
  const setModelError = (modelError: string) => todo ? todo.change({ modelError }) : setGlobalError(modelError)
  const selectModel = (model: string) => todo ? todo.change({ model }) : setGlobalModel(model)
  const choice: WorkerChoice | undefined = !isRestrictedCloud() && !selectedItem && savePreference ? {
    current: selectedModel, saved: state.preferences['model.worker'] ?? '', catalog, busy: saving,
    unavailable: !!selectedModel && !explicitModel, error: todo?.modelError ?? globalError,
    change(value: string) {
      if (value && !workerOverride(undefined, value, catalog)) return
      setModelError(''); selectModel(value)
    },
    async save(value: string) {
      if (saving || !state.connected || (value && value !== explicitModel)) return
      setSaving(true); setModelError('')
      try {
        await savePreference('model.worker', value || null)
        if (mounted.current) selectModel('')
      } catch {
        if (mounted.current) setModelError('执行模型偏好保存失败，请重试')
      } finally {
        if (mounted.current) setSaving(false)
      }
    },
  } : undefined
  useEffect(() => () => { mounted.current = false }, [])
  useEffect(() => {
    if (isRestrictedCloud() || selectedItem || !state.connected || !transport || typeof transport.workerTemplates !== 'function') return
    const controller = new AbortController()
    void transport.workerTemplates(true, controller.signal)
      .then((rows) => {
        if (!controller.signal.aborted && Array.isArray(rows)) setWorkerTemplates(rows)
      })
      .catch(() => { /* Keep composer usable when template catalog is temporarily unavailable. */ })
    return () => controller.abort()
  }, [transport, selectedItem, state.connected, state.workers])
  useEffect(() => {
    const initialShared = readSharedGlobalDraft()
    if (initialShared && !drafts.read('global').text) drafts.update('global', { text: initialShared })
    const unsubShared = subscribeSharedGlobalDraft(text => {
      if (drafts.read('global').text !== text) drafts.update('global', { text })
    })
    const unsubLocal = drafts.subscribe(() => writeSharedGlobalDraft(drafts.read('global').text))
    return () => { unsubShared(); unsubLocal() }
  }, [drafts])
  useEffect(() => {
    const append = (text: string) => {
      todos?.composer?.release()
      drafts.update('global', { text: [drafts.read('global').text, text].filter(Boolean).join('\n') })
    }
    const initial = takeGlobalSeed()
    if (initial) append(initial)
    return subscribeGlobalSeed(append)
  }, [drafts, todos?.composer])
  return { drafts, saving, todo, selectedExecutor, setSelectedExecutor, selectedTemplate, setSelectedTemplate, workerTemplates, selectedModel, explicitModel, readyAgents, choice, selectModel, setModelError }
}
