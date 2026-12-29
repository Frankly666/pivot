import { ChevronDown, ExternalLink, SlidersHorizontal } from 'lucide-react'
import type { ExecutorProfileDto, ExecutorProfileRequest } from '../../contracts/api'
import { CopyButton } from '../mission/CopyButton'
import ExecutorAgentIcon from './ExecutorAgentIcon'
import { GroupedModelSelect } from './GroupedModelSelect'
import { AGENT_INSTALL_META, GUIDES, type ExecutorCatalogEntry } from './executorCatalog'

const EFFORTS: readonly { readonly value: ExecutorProfileRequest['effort']; readonly label: string }[] = [
  { value: 'low', label: '低' },
  { value: 'medium', label: '中' },
  { value: 'high', label: '高' },
]

export interface IntranetAgentCardProps {
  readonly entry: ExecutorCatalogEntry
  readonly profile: ExecutorProfileDto
  readonly onlineVersion: string | null
  readonly needsAuth?: boolean
  readonly models: readonly string[]
  readonly expanded: boolean
  readonly saving: boolean
  readonly saveState: 'idle' | 'saved' | 'error'
  readonly saveError: string
  readonly onToggleExpand: () => void
  readonly onSave: (patch: Partial<ExecutorProfileRequest>) => void
  readonly onQuickConfig?: () => void
}

export function IntranetAgentCard({
  entry,
  profile,
  onlineVersion,
  needsAuth = false,
  models,
  expanded,
  saving,
  saveState,
  saveError,
  onToggleExpand,
  onSave,
  onQuickConfig,
}: IntranetAgentCardProps) {
  const guide = GUIDES[entry.id]
  const meta = AGENT_INSTALL_META[entry.id] ?? { protocol: 'native', installCmd: '' }
  const modelOptions = models.includes(profile.model) || !profile.model ? models : [profile.model, ...models]
  const isOnline = onlineVersion !== null
  const panelId = `iah-panel-${entry.id}`
  const canWrite = profile.allowed_access.includes('worktree')
  const toggleWrite = () => {
    const next = canWrite
      ? profile.allowed_access.filter((a) => a !== 'worktree')
      : [...new Set(['readonly', ...profile.allowed_access, 'worktree'])]
    onSave({ allowed_access: next.length ? next : ['readonly'] })
  }

  return (
    <article className="iah-agent" data-iah-agent={entry.id} data-online={isOnline ? 'true' : undefined}>
      <div className="iah-agent__summary">
        <div className="iah-agent__icon">
          <ExecutorAgentIcon executorClass={entry.id} size={20} />
        </div>
        <div className="iah-agent__info">
          <div className="iah-agent__name-row">
            <span className="iah-agent__name">{entry.label}</span>
            <span className="iah__pill">{meta.protocol === 'acp' ? 'ACP' : '原生'}</span>
          </div>
          {guide && <span className="iah-agent__desc">{guide.use}</span>}
        </div>
        <span className={`iah__pill${isOnline ? ' iah__pill--ok' : needsAuth ? ' iah__pill--warn' : ''}`}>
          <i className="iah__dot" aria-hidden="true" />
          {isOnline ? `在线 · ${onlineVersion}` : needsAuth ? '已安装 · 需登录' : '未检测到'}
        </span>
        <span className="iah__pill" data-access-pill={canWrite ? 'worktree' : 'readonly'}>
          {canWrite ? '可读写' : '只读'}
        </span>
        <button
          type="button"
          role="switch"
          className="iah-switch"
          aria-checked={profile.enabled}
          aria-label={`启用 ${entry.label}`}
          disabled={saving}
          onClick={() => onSave({ enabled: !profile.enabled })}
        >
          <span className="iah-switch__thumb" aria-hidden="true" />
        </button>
        <button
          type="button"
          className="iah-agent__expand"
          aria-expanded={expanded}
          aria-controls={panelId}
          aria-label={`${expanded ? '收起' : '配置'} ${entry.label}`}
          onClick={onToggleExpand}
        >
          <ChevronDown size={16} className="iah-agent__chevron" aria-hidden="true" />
        </button>
      </div>

      {expanded && (
        <div className="iah-agent__panel" id={panelId}>
          <div className="iah-agent__grid">
            <div className="iah-field">
              <span className="iah-field__label">默认模型</span>
              <GroupedModelSelect
                role="worker"
                value={profile.model}
                models={modelOptions}
                disabled={saving}
                ariaLabel={`${entry.label} 默认模型`}
                onChange={(next) => onSave({ model: next })}
              />
            </div>

            <div className="iah-field">
              <span className="iah-field__label">思考强度</span>
              <div className="iah-seg" role="group" aria-label={`${entry.label} 思考强度`}>
                {EFFORTS.map((item) => (
                  <button
                    key={item.value}
                    type="button"
                    aria-pressed={profile.effort === item.value}
                    disabled={saving}
                    onClick={() => onSave({ effort: item.value })}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="iah-field">
              <span className="iah-field__label">并发上限</span>
              <div className="iah-stepper" role="group" aria-label={`${entry.label} 并发上限`}>
                <button
                  type="button"
                  aria-label="减少并发"
                  disabled={saving || profile.max_concurrent <= 1}
                  onClick={() => onSave({ max_concurrent: Math.max(1, profile.max_concurrent - 1) })}
                >
                  −
                </button>
                <span>{profile.max_concurrent}</span>
                <button
                  type="button"
                  aria-label="增加并发"
                  disabled={saving || profile.max_concurrent >= 8}
                  onClick={() => onSave({ max_concurrent: Math.min(8, profile.max_concurrent + 1) })}
                >
                  +
                </button>
              </div>
            </div>

            <div className="iah-field">
              <span className="iah-field__label">允许改代码（worktree）</span>
              <button
                type="button"
                role="switch"
                className="iah-switch"
                aria-checked={canWrite}
                aria-label={`${entry.label} 允许改代码（worktree）`}
                disabled={saving}
                onClick={toggleWrite}
              >
                <span className="iah-switch__thumb" aria-hidden="true" />
              </button>
            </div>
          </div>

          {!isOnline && needsAuth && entry.id === 'cursor' && (
            <div className="iah-install">
              <div className="iah-install__head">
                <span>已完成 CLI 安装，登录 Cursor 账号或配置 CURSOR_API_KEY 后自动上线</span>
                {guide && <a className="iah-install__link" href={guide.url} target="_blank" rel="noopener noreferrer">
                  官方文档 <ExternalLink size={12} aria-hidden="true" />
                </a>}
              </div>
              <div className="iah-cmd">
                <code>cursor-agent login</code>
                <CopyButton text="cursor-agent login" label="复制 Cursor CLI 登录命令" />
              </div>
            </div>
          )}

          {!isOnline && !needsAuth && guide && meta.installCmd && (
            <div className="iah-install">
              <div className="iah-install__head">
                <span>在执行机安装官方 CLI 后自动检测上线</span>
                <a className="iah-install__link" href={guide.url} target="_blank" rel="noopener noreferrer">
                  官方文档 <ExternalLink size={12} aria-hidden="true" />
                </a>
              </div>
              <div className="iah-cmd">
                <code>{meta.installCmd}</code>
                <CopyButton text={meta.installCmd} label={`复制 ${entry.label} 安装命令`} />
              </div>
            </div>
          )}

          {onQuickConfig && (
            <div className="iah-agent__footer">
              <button type="button" className="iah__btn" onClick={onQuickConfig}>
                <SlidersHorizontal size={13} aria-hidden="true" />
                对话微调
              </button>
            </div>
          )}

          {saving && <p className="iah__notice" role="status">正在保存…</p>}
          {!saving && saveState === 'saved' && <p className="iah__notice" role="status">已保存，新任务立即生效。</p>}
          {!saving && saveState === 'error' && <p className="iah__notice iah__notice--error" role="alert">{saveError || '保存失败，请重试。'}</p>}
        </div>
      )}
    </article>
  )
}
