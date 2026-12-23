import { BookOpen, Clock3, CornerDownLeft } from 'lucide-react'

export interface SlashOption {
  readonly id: 'skill' | 'schedule'
  readonly command: string
  readonly insert: string
  readonly title: string
  readonly description: string
}

export function getSlashOptions(draft: string, canPackage: boolean, canSchedule: boolean): readonly SlashOption[] {
  const trimmed = draft.trimStart()
  if (!trimmed.startsWith('/') || /\s/.test(trimmed)) return []
  const needle = trimmed.slice(1).toLowerCase()
  const all: SlashOption[] = []
  if (canPackage) {
    all.push({
      id: 'skill',
      command: '/skill',
      insert: '/skill ',
      title: '沉淀为技能',
      description: '把当前流程封装成可复用的能力技能',
    })
  }
  if (canSchedule) {
    all.push({
      id: 'schedule',
      command: '/定时',
      insert: '/定时 ',
      title: '新建计划',
      description: '按自然语言创建周期或定时执行任务',
    })
  }
  if (!needle) return all
  return all.filter(item =>
    item.command.toLowerCase().includes(needle)
    || (item.id === 'schedule' && 'schedule'.startsWith(needle))
    || item.title.includes(needle),
  )
}

export function ComposerSlashMenu({
  options,
  activeIndex,
  onHover,
  onSelect,
}: {
  readonly options: readonly SlashOption[]
  readonly activeIndex: number
  readonly onHover: (index: number) => void
  readonly onSelect: (option: SlashOption) => void
}) {
  if (!options.length) return null
  return (
    <div className="composer-slash-menu" role="listbox" aria-label="快捷命令">
      <div className="composer-slash-menu__head">
        <span>快捷命令</span>
        <kbd>↑↓ 选择 · Tab 补全</kbd>
      </div>
      {options.map((option, index) => {
        const active = index === activeIndex
        return (
          <button
            key={option.id}
            type="button"
            role="option"
            aria-selected={active}
            className={`tb-command-hint composer-slash-item${active ? ' is-active' : ''}`}
            onMouseEnter={() => onHover(index)}
            onMouseDown={event => event.preventDefault()}
            onClick={() => onSelect(option)}
          >
            <span className="composer-slash-item__icon" aria-hidden="true">
              {option.id === 'skill' ? <BookOpen size={15} strokeWidth={1.6} /> : <Clock3 size={15} strokeWidth={1.6} />}
            </span>
            <span className="composer-slash-item__body">
              <span className="composer-slash-item__top">
                <strong>{option.command}</strong>
                <span>{option.title}</span>
              </span>
              <small>{option.description}</small>
            </span>
            <CornerDownLeft size={13} strokeWidth={1.6} className="composer-slash-item__enter" aria-hidden="true" />
          </button>
        )
      })}
    </div>
  )
}
