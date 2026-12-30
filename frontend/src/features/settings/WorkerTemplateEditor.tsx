import { useState } from 'react'
import type { CapabilityView, Tier } from '../../contracts/capabilities'
import type { WorkerTemplateDto, WorkerTemplateEffort, WorkerTemplateWrite } from '../../contracts/workerTemplates'
import { CraftSelect } from '../../ui/CraftSelect'
import { EXECUTOR_CATALOG } from './executorCatalog'

const SLUG_RE = /^[a-z][a-z0-9-]{1,39}$/
const TIER_OPTIONS = [
  { value: 'readonly', label: '只读' },
  { value: 'worktree', label: '工作区改代码' },
  { value: 'external', label: '外部操作（需审批）' },
] as const
const EFFORT_OPTIONS = [
  { value: '', label: '沿用默认' },
  { value: 'low', label: '低' },
  { value: 'medium', label: '中' },
  { value: 'high', label: '高' },
] as const
const KIND_LABELS: Readonly<Record<string, string>> = { skill: '技能', mcp: 'MCP', tool: '工具' }

interface Props {
  readonly initial?: WorkerTemplateDto
  readonly templates: readonly WorkerTemplateDto[]
  readonly capabilities: readonly CapabilityView[]
  readonly disabled: boolean
  readonly onCancel: () => void
  readonly onSave: (slug: string, body: WorkerTemplateWrite) => Promise<void>
}

export function WorkerTemplateEditor({ initial, templates, capabilities, disabled, onCancel, onSave }: Props) {
  const editing = Boolean(initial)
  const [slug, setSlug] = useState(initial?.slug ?? '')
  const [name, setName] = useState(initial?.name ?? '')
  const [summary, setSummary] = useState(initial?.summary ?? '')
  const [whenToUse, setWhenToUse] = useState(initial?.when_to_use ?? '')
  const [instructions, setInstructions] = useState(initial?.instructions ?? '')
  const [accessTier, setAccessTier] = useState<Tier>(initial?.access_tier ?? 'readonly')
  const [equipment, setEquipment] = useState<string[]>(() => [...(initial?.equipment ?? [])])
  const [inheritAuto, setInheritAuto] = useState(initial?.inherit_global_auto_attach ?? false)
  const [executor, setExecutor] = useState(initial?.executor ?? '')
  const [model, setModel] = useState(initial?.model ?? '')
  const [effort, setEffort] = useState(initial?.effort ?? '')
  const [timeoutS, setTimeoutS] = useState(initial?.timeout_s != null ? String(initial.timeout_s) : '')
  const [reviewTemplate, setReviewTemplate] = useState(initial?.handoff?.review_template ?? '')
  const [autoRework, setAutoRework] = useState(initial?.handoff?.auto_rework_on_findings ?? true)
  const [maxRounds, setMaxRounds] = useState(String(initial?.handoff?.max_review_rounds ?? 2))
  const [enabled, setEnabled] = useState(initial?.enabled ?? true)
  const [error, setError] = useState('')

  const capOptions = [
    ...capabilities.map((cap) => ({
      key: `${cap.kind}:${cap.slug}`,
      label: `${KIND_LABELS[cap.kind] ?? cap.kind} · ${cap.name}`,
      hint: cap.enabled ? cap.access_tier : '已停用',
    })),
    ...equipment
      .filter((key) => !capabilities.some((cap) => `${cap.kind}:${cap.slug}` === key))
      .map((key) => ({ key, label: key, hint: '未安装' })),
  ]
  const reviewOptions = [
    { value: '', label: '不自动接力' },
    ...templates
      .filter((tpl) => tpl.slug !== slug.trim())
      .map((tpl) => ({ value: tpl.slug, label: `${tpl.name} (${tpl.slug})` })),
  ]
  const executorOptions = [
    { value: '', label: '自动路由' },
    ...EXECUTOR_CATALOG.map((entry) => ({ value: entry.id, label: entry.label })),
  ]

  function toggleEquipment(key: string) {
    setEquipment((current) => current.includes(key) ? current.filter((item) => item !== key) : [...current, key])
  }

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault()
    const cleanSlug = slug.trim()
    const cleanName = name.trim()
    const cleanInstructions = instructions.trim()
    if (!SLUG_RE.test(cleanSlug)) {
      setError('标识须以小写字母开头，由小写字母、数字或连字符组成（2–40 位）。')
      return
    }
    if (!cleanName) {
      setError('请填写模板名称。')
      return
    }
    if (!cleanInstructions) {
      setError('请填写角色指令。')
      return
    }
    const parsedTimeout = timeoutS.trim() ? Number.parseInt(timeoutS.trim(), 10) : null
    if (parsedTimeout !== null && (!Number.isFinite(parsedTimeout) || parsedTimeout < 30 || parsedTimeout > 7200)) {
      setError('超时秒数需在 30 到 7200 之间。')
      return
    }
    const parsedRounds = Number.parseInt(maxRounds, 10)
    if (reviewTemplate && (!Number.isFinite(parsedRounds) || parsedRounds < 1 || parsedRounds > 3)) {
      setError('最大复核轮次需在 1 到 3 之间。')
      return
    }
    if (reviewTemplate && reviewTemplate === cleanSlug) {
      setError('模板不能复核自身。')
      return
    }
    setError('')
    const body: WorkerTemplateWrite = {
      slug: cleanSlug,
      name: cleanName,
      summary: summary.trim(),
      when_to_use: whenToUse.trim(),
      instructions: cleanInstructions,
      equipment,
      inherit_global_auto_attach: inheritAuto,
      access_tier: accessTier,
      executor: executor || null,
      model: model.trim() || null,
      effort: (effort || null) as WorkerTemplateEffort | null,
      timeout_s: parsedTimeout,
      handoff: reviewTemplate
        ? { review_template: reviewTemplate, auto_rework_on_findings: autoRework, max_review_rounds: parsedRounds }
        : null,
      enabled,
    }
    try {
      await onSave(cleanSlug, body)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '保存失败，请重试。')
    }
  }

  return (
    <form className="cap-form" autoComplete="off" aria-busy={disabled || undefined} onSubmit={(e) => void handleSubmit(e)}>
      <fieldset disabled={disabled}>
        <label>
          模板名称
          <input required maxLength={40} value={name} onChange={(e) => setName(e.target.value)} placeholder="如：检查 MR" />
        </label>
        <label>
          标识 slug
          <input
            required
            readOnly={editing}
            pattern="[a-z][a-z0-9\-]{1,39}"
            value={slug}
            onChange={(e) => setSlug(e.target.value)}
            placeholder="如：mr-reviewer"
          />
        </label>
        <label className="span">
          一句话简介
          <input maxLength={200} value={summary} onChange={(e) => setSummary(e.target.value)} placeholder="供列表展示" />
        </label>
        <label className="span">
          适用场景（供主脑和协调器选人）
          <input maxLength={300} value={whenToUse} onChange={(e) => setWhenToUse(e.target.value)} placeholder="如：需要审查代码改动或 MR diff 时使用" />
        </label>
        <label className="span">
          角色指令 / 检查清单
          <textarea
            rows={6}
            required
            maxLength={12000}
            value={instructions}
            onChange={(e) => setInstructions(e.target.value)}
            placeholder="写清角色职责、规范、产出格式与禁止事项"
          />
        </label>
        <div className="cap-form__field">
          <span>默认权限档位</span>
          <CraftSelect ariaLabel="默认权限档位" value={accessTier} options={[...TIER_OPTIONS]} onChange={(next) => setAccessTier(next as Tier)} />
        </div>
        <div className="cap-form__field">
          <span>指定执行器</span>
          <CraftSelect ariaLabel="指定执行器" value={executor} options={executorOptions} onChange={setExecutor} />
        </div>
        <label>
          覆盖模型（可选）
          <input maxLength={128} value={model} onChange={(e) => setModel(e.target.value)} placeholder="留空则沿用全局档案" />
        </label>
        <div className="cap-form__field">
          <span>思考强度</span>
          <CraftSelect ariaLabel="思考强度" value={effort} options={[...EFFORT_OPTIONS]} onChange={setEffort} />
        </div>
        <label>
          超时秒数（可选）
          <input type="number" min={30} max={7200} value={timeoutS} onChange={(e) => setTimeoutS(e.target.value)} placeholder="30–7200，留空默认" />
        </label>
        <label>
          <span>继承全局自动挂载能力</span>
          <input type="checkbox" checked={inheritAuto} onChange={(e) => setInheritAuto(e.target.checked)} />
        </label>
        <div className="cap-form__field span">
          <span>预设能力清单（默认仅装勾选项目）</span>
          {capOptions.length === 0 ? (
            <p className="cap-form__note">能力库暂无条目，可先前往「工具与技能」安装后再勾选。</p>
          ) : (
            <div className="flex flex-wrap gap-2">
              {capOptions.map((item) => (
                <label key={item.key} className="inline-flex items-center gap-1.5 text-xs">
                  <input
                    type="checkbox"
                    checked={equipment.includes(item.key)}
                    onChange={() => toggleEquipment(item.key)}
                  />
                  <span>{item.label}</span>
                  <small>{item.hint}</small>
                </label>
              ))}
            </div>
          )}
        </div>
        <div className="cap-form__field">
          <span>自动接力复核模板</span>
          <CraftSelect ariaLabel="自动接力复核模板" value={reviewTemplate} options={reviewOptions} onChange={setReviewTemplate} />
        </div>
        {reviewTemplate && (
          <>
            <label>
              最大复核轮次（1–3）
              <input type="number" min={1} max={3} value={maxRounds} onChange={(e) => setMaxRounds(e.target.value)} />
            </label>
            <label>
              <span>发现阻塞问题自动返工</span>
              <input type="checkbox" checked={autoRework} onChange={(e) => setAutoRework(e.target.checked)} />
            </label>
          </>
        )}
        <label>
          <span>启用此模板</span>
          <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
        </label>
        {error && <p role="alert" className="cap-form__error">{error}</p>}
        <footer>
          <button type="button" className="p2p-btn" onClick={onCancel}>取消</button>
          <button type="submit" className="p2p-btn p2p-btn--primary">{editing ? '保存修改' : '创建模板'}</button>
        </footer>
      </fieldset>
    </form>
  )
}
