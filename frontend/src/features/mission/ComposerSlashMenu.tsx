import { BookOpen, Clock3, CornerDownLeft, ListTodo, Settings2, SquareTerminal, Wrench } from 'lucide-react'

export interface SlashOption {
  readonly id: 'skill' | 'schedule' | 'config' | 'status' | 'tasks' | 'install'
  readonly command: string
  readonly insert: string
  readonly title: string
  readonly description: string
}

const DAILY_CODEX_COMMANDS: readonly SlashOption[] = [
  {
    id: 'config',
    command: '/config',
    insert: '请帮我一键检查并配置当前环境：查看主脑模型、全部 7 个官方 Agent、在线执行机和工作区，并给出可确认的配置建议。',
    title: '一键诊断配置',
    description: '检查主脑模型、Agent、执行机与能力库并给出确认卡',
  },
  {
    id: 'status',
    command: '/status',
    insert: '运行命令检查工作区文件、Node/Python/Git 版本以及已安装的官方 CLI（claude、codex、gemini），并简洁汇报。',
    title: '检查机器环境',
    description: '运行命令核对工作区目录、运行时与官方 CLI 版本',
  },
  {
    id: 'tasks',
    command: '/tasks',
    insert: '列出当前看板上的任务状态，帮我总结优先级和下一步建议。',
    title: '查看看板任务',
    description: '读取当前任务列表并梳理待处理事项',
  },
  {
    id: 'install',
    command: '/install',
    insert: '检查本机尚未安装的官方 Agent CLI（Claude Code / Codex / Gemini / OpenCode / Goose），给出可直接执行的安装或启用步骤。',
    title: '安装官方 Agent',
    description: '检测缺失 CLI 并协助在机器上完成安装与验证',
  },
]

export function getSlashOptions(draft: string, canPackage: boolean, canSchedule: boolean, dailyCodex = false): readonly SlashOption[] {
  const trimmed = draft.trimStart()
  if (!trimmed.startsWith('/') || /\s/.test(trimmed)) return []
  const needle = trimmed.slice(1).toLowerCase()
  const all: SlashOption[] = []
  if (dailyCodex) all.push(...DAILY_CODEX_COMMANDS)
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

function slashIcon(id: SlashOption['id']) {
  if (id === 'skill') return <BookOpen size={15} strokeWidth={1.6} />
  if (id === 'schedule') return <Clock3 size={15} strokeWidth={1.6} />
  if (id === 'config') return <Settings2 size={15} strokeWidth={1.6} />
  if (id === 'status') return <SquareTerminal size={15} strokeWidth={1.6} />
  if (id === 'tasks') return <ListTodo size={15} strokeWidth={1.6} />
  return <Wrench size={15} strokeWidth={1.6} />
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
              {slashIcon(option.id)}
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
