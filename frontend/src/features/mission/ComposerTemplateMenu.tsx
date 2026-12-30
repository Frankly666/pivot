import { Bot, CornerDownLeft } from 'lucide-react'
import type { WorkerTemplateDto } from '../../contracts/workerTemplates'

const TIER_LABELS: Readonly<Record<string, string>> = {
  readonly: '只读',
  worktree: '改代码',
  external: '需审批',
}

export function getTemplateMentionOptions(
  draft: string,
  templates: readonly WorkerTemplateDto[] | undefined,
): readonly WorkerTemplateDto[] {
  if (!templates?.length) return []
  const trimmed = draft.trimStart()
  if (!trimmed.startsWith('@') || /\s/.test(trimmed)) return []
  const needle = trimmed.slice(1).toLowerCase()
  const enabled = templates.filter((tpl) => tpl.enabled)
  if (!needle) return enabled
  return enabled.filter(
    (tpl) => tpl.slug.toLowerCase().includes(needle) || tpl.name.toLowerCase().includes(needle),
  )
}

export function ComposerTemplateMenu({
  options,
  activeIndex,
  onHover,
  onSelect,
}: {
  readonly options: readonly WorkerTemplateDto[]
  readonly activeIndex: number
  readonly onHover: (index: number) => void
  readonly onSelect: (template: WorkerTemplateDto) => void
}) {
  if (!options.length) return null
  return (
    <div className="composer-slash-menu" role="listbox" aria-label="选择 Worker 模板">
      <div className="composer-slash-menu__head">
        <span>Worker 模板</span>
        <kbd>↑↓ 选择 · Tab 选中</kbd>
      </div>
      {options.map((tpl, index) => {
        const active = index === activeIndex
        return (
          <button
            key={tpl.slug}
            type="button"
            role="option"
            aria-selected={active}
            className={`tb-command-hint composer-slash-item${active ? ' is-active' : ''}`}
            onMouseEnter={() => onHover(index)}
            onMouseDown={(event) => event.preventDefault()}
            onClick={() => onSelect(tpl)}
          >
            <span className="composer-slash-item__icon" aria-hidden="true">
              <Bot size={15} strokeWidth={1.6} />
            </span>
            <span className="composer-slash-item__body">
              <span className="composer-slash-item__top">
                <strong>@{tpl.slug}</strong>
                <span>{tpl.name} · {TIER_LABELS[tpl.access_tier] ?? tpl.access_tier}</span>
              </span>
              <small>{tpl.summary || tpl.when_to_use || '套用该 Worker 模板执行本次任务'}</small>
            </span>
            <CornerDownLeft size={13} strokeWidth={1.6} className="composer-slash-item__enter" aria-hidden="true" />
          </button>
        )
      })}
    </div>
  )
}
