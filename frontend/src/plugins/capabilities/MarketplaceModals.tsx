import { useEffect, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { AlertTriangle, BadgeCheck, CheckCircle2, ExternalLink, FolderOpen, Globe, Link2, Plus, Trash2, X } from 'lucide-react'
import type { MarketplaceItem, MarketplaceSource, MarketplaceUpdatePolicy } from '../../contracts/marketplace'

const TIER_LABEL: Record<string, string> = {
  readonly: '只读',
  worktree: '工作区读写',
  external: '外部操作',
}

function useEscClose(open: boolean, onClose: () => void) {
  useEffect(() => {
    if (!open) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.preventDefault(); onClose() }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])
}

function portalModal(node: ReactNode): ReactNode {
  return typeof document !== 'undefined' && document.body && import.meta.env.MODE !== 'test'
    ? createPortal(node, document.body)
    : node
}

export function MarketplaceReviewDialog({
  item,
  busy,
  onClose,
  onInstall,
  onToggleEnabled,
  onUninstall,
}: {
  readonly item: MarketplaceItem | null
  readonly busy: boolean
  readonly onClose: () => void
  readonly onInstall: (item: MarketplaceItem) => void
  readonly onToggleEnabled: (item: MarketplaceItem) => void
  readonly onUninstall: (item: MarketplaceItem) => void
}) {
  useEscClose(!!item, onClose)
  if (!item) return null
  const primaryLabel = item.update_available
    ? (item.update_hold_reason ? '审核并更新' : `更新到 v${item.version}`)
    : (item.review_required ? '审核并安装' : '安装并启用')
  return portalModal(
    <div className="mp-scrim" role="presentation" onClick={e => { if (e.target === e.currentTarget) onClose() }}>
      <div className="mp-dialog" role="dialog" aria-modal="true" aria-label={`详情：${item.name}`} data-mp-review="">
        <header className="mp-dialog__head">
          <div className="mp-dialog__title">
            <div className="mp-dialog__name">
              <strong>{item.name}</strong>
              {item.verified && <BadgeCheck size={16} className="mp-verified" aria-label="官方校验" />}
            </div>
            <span className="mp-dialog__meta">
              {item.publisher} · {item.catalog_name} · v{item.version}
              {item.source_url && (
                <a href={item.source_url} target="_blank" rel="noreferrer" className="mp-dialog__link">
                  来源 <ExternalLink size={11} aria-hidden />
                </a>
              )}
            </span>
          </div>
          <button type="button" className="mp-icon-btn" aria-label="关闭" onClick={onClose}>
            <X size={16} aria-hidden />
          </button>
        </header>

        <div className="mp-dialog__body">
          <p className="mp-dialog__summary">{item.summary}</p>
          <div className="mp-dialog__tags">
            <span className="mp-tag">{item.kind === 'mcp' ? 'MCP 服务' : item.kind === 'plugin' ? '插件工作流' : 'Skill 技能'}</span>
            <span className="mp-tag">{TIER_LABEL[item.access_tier] ?? item.access_tier}</span>
            {item.permissions.map(perm => <span key={perm} className="mp-tag">{perm}</span>)}
          </div>

          {item.update_hold_reason && (
            <div className="mp-notice is-warn" role="status">
              <AlertTriangle size={14} aria-hidden />
              <span>
                {item.update_hold_reason === 'access'
                  ? '新版本申请了更高权限，已暂停自动更新，请核对下方定义后手动确认。'
                  : '新版本来源仓库已变化，已暂停自动更新，请人工核对。'}
              </span>
            </div>
          )}

          {item.env_keys.length > 0 && (
            <section className="mp-section-box">
              <h3>所需环境变量（仅保存在本机，不写入数据库）</h3>
              <ul className="mp-env-list">
                {item.env_keys.map(key => {
                  const ready = !!item.env_status[key]
                  return (
                    <li key={key} className={ready ? 'is-ok' : 'is-miss'}>
                      {ready ? <CheckCircle2 size={13} aria-hidden /> : <AlertTriangle size={13} aria-hidden />}
                      <code>{key}</code>
                      <span>{ready ? '本机已就绪' : '需在本机配置后调用'}</span>
                    </li>
                  )
                })}
              </ul>
            </section>
          )}

          <section className="mp-section-box">
            <h3>{item.kind === 'skill' ? 'SKILL.md 定义预览' : item.kind === 'plugin' ? 'plugin.yaml 工作流定义预览' : 'MCP 配置定义预览'}</h3>
            <pre className="mp-code">{item.preview}</pre>
          </section>
        </div>

        <footer className="mp-dialog__foot">
          {item.installed ? (
            <>
              {!(item.kind === 'plugin' && item.builtin_plugin) && (
                <button type="button" className="p2p-btn p2p-btn--ghost mp-danger-btn" disabled={busy} onClick={() => onUninstall(item)}>
                  卸载
                </button>
              )}
              {item.kind !== 'plugin' && (
                <button type="button" className="p2p-btn" disabled={busy} onClick={() => onToggleEnabled(item)}>
                  {item.enabled ? '停用' : '启用'}
                </button>
              )} {item.kind === 'plugin' && item.builtin_plugin && <span className="mp-dialog__meta">内置插件受保护</span>}
              {item.update_available && (
                <button type="button" className="p2p-btn p2p-btn--primary" disabled={busy} onClick={() => onInstall(item)}>
                  {primaryLabel}
                </button>
              )}
            </>
          ) : (
            <>
              <button type="button" className="p2p-btn p2p-btn--ghost" disabled={busy} onClick={onClose}>取消</button>
              <button type="button" className="p2p-btn p2p-btn--primary" disabled={busy} onClick={() => onInstall(item)}>
                {primaryLabel}
              </button>
            </>
          )}
        </footer>
      </div>
    </div>
  )
}

export function MarketplaceSourcesDialog({
  open,
  sources,
  policy,
  busy,
  onClose,
  onAddSource,
  onRemoveSource,
  onPolicyChange,
}: {
  readonly open: boolean
  readonly sources: readonly MarketplaceSource[]
  readonly policy: MarketplaceUpdatePolicy
  readonly busy: boolean
  readonly onClose: () => void
  readonly onAddSource: (req: { name: string; kind: 'http' | 'local_dir'; location: string }) => Promise<void>
  readonly onRemoveSource: (sourceId: string) => void
  readonly onPolicyChange: (policy: MarketplaceUpdatePolicy) => void
}) {
  const [name, setName] = useState('')
  const [kind, setKind] = useState<'http' | 'local_dir'>('http')
  const [location, setLocation] = useState('')
  const [err, setErr] = useState('')
  useEscClose(open, onClose)
  if (!open) return null

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    setErr('')
    try {
      await onAddSource({ name: name.trim(), kind, location: location.trim() })
      setName('')
      setLocation('')
    } catch (cause) {
      setErr(cause instanceof Error ? cause.message : '添加目录源失败')
    }
  }

  return portalModal(
    <div className="mp-scrim" role="presentation" onClick={e => { if (e.target === e.currentTarget) onClose() }}>
      <div className="mp-dialog" role="dialog" aria-modal="true" aria-label="管理商城目录源" data-mp-sources="">
        <header className="mp-dialog__head">
          <div className="mp-dialog__title">
            <strong>目录源与更新策略</strong>
            <span className="mp-dialog__meta">零服务器托管 Git/HTTPS 静态 index.json 或本机目录，未来可无缝切换至中心 Hub</span>
          </div>
          <button type="button" className="mp-icon-btn" aria-label="关闭" onClick={onClose}>
            <X size={16} aria-hidden />
          </button>
        </header>

        <div className="mp-dialog__body">
          <section className="mp-section-box">
            <h3>自动更新策略</h3>
            <div className="mp-policy-row">
              {([['auto', '自动更新', '权限未扩大且来源未变时自动更新'], ['manual', '仅手动', '所有版本均由你审阅后更新']] as const).map(([val, label, desc]) => (
                <button
                  key={val}
                  type="button"
                  className={`mp-policy-opt${policy === val ? ' is-active' : ''}`}
                  disabled={busy}
                  onClick={() => onPolicyChange(val)}
                >
                  <strong>{label}</strong>
                  <span>{desc}</span>
                </button>
              ))}
            </div>
          </section>

          <section className="mp-section-box">
            <h3>已订阅目录 ({sources.length})</h3>
            <div className="mp-source-list">
              {sources.map(src => (
                <div key={src.id} className="mp-source-row">
                  <span className="mp-source-row__icon" aria-hidden>
                    {src.kind === 'local_dir' ? <FolderOpen size={14} /> : <Globe size={14} />}
                  </span>
                  <div className="mp-source-row__info">
                    <strong>{src.name}</strong>
                    <span title={src.location}>{src.location} · {src.count} 项{src.error ? ` · ${src.error}` : ''}</span>
                  </div>
                  {src.kind !== 'builtin' && (
                    <button type="button" className="mp-icon-btn" aria-label={`移除目录 ${src.name}`} disabled={busy} onClick={() => onRemoveSource(src.id)}>
                      <Trash2 size={14} aria-hidden />
                    </button>
                  )}
                </div>
              ))}
            </div>
          </section>

          <form className="mp-section-box mp-source-form" onSubmit={e => void submit(e)}>
            <h3>订阅新目录源</h3>
            <div className="mp-seg mp-seg--compact">
              <button type="button" className={kind === 'http' ? 'is-active' : undefined} onClick={() => setKind('http')}>HTTPS 目录 URL</button>
              <button type="button" className={kind === 'local_dir' ? 'is-active' : undefined} onClick={() => setKind('local_dir')}>本机工作区目录</button>
            </div>
            <input className="mp-input" placeholder="目录名称，如：团队私有技能库" value={name} onChange={e => setName(e.target.value)} required maxLength={48} />
            <input
              className="mp-input"
              placeholder={kind === 'http' ? 'https://raw.githubusercontent.com/<org>/<repo>/main/index.json' : '/srv/workspace/marketplace'}
              value={location}
              onChange={e => setLocation(e.target.value)}
              required
            />
            {err && <p className="mp-error" role="alert">{err}</p>}
            <button type="submit" className="p2p-btn p2p-btn--primary" disabled={busy || !name.trim() || !location.trim()}>
              <Plus size={14} aria-hidden />添加目录源
            </button>
          </form>
        </div>
      </div>
    </div>
  )
}

export function MarketplaceUrlInstallDialog({
  open,
  busy,
  onClose,
  onSubmit,
}: {
  readonly open: boolean
  readonly busy: boolean
  readonly onClose: () => void
  readonly onSubmit: (url: string) => Promise<void>
}) {
  const [url, setUrl] = useState('')
  const [err, setErr] = useState('')
  useEscClose(open, onClose)
  if (!open) return null
  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    setErr('')
    try {
      await onSubmit(url.trim())
      setUrl('')
      onClose()
    } catch (cause) {
      setErr(cause instanceof Error ? cause.message : '安装失败')
    }
  }
  return portalModal(
    <div className="mp-scrim" role="presentation" onClick={e => { if (e.target === e.currentTarget) onClose() }}>
      <div className="mp-dialog mp-dialog--sm" role="dialog" aria-modal="true" aria-label="从 URL 安装能力">
        <header className="mp-dialog__head">
          <div className="mp-dialog__title">
            <strong>从 URL 安装 Skill 或 MCP</strong>
            <span className="mp-dialog__meta">支持公开 HTTPS 的 SKILL.md、mcpServers JSON 或目录项 manifest</span>
          </div>
          <button type="button" className="mp-icon-btn" aria-label="关闭" onClick={onClose}>
            <X size={16} aria-hidden />
          </button>
        </header>
        <form className="mp-dialog__body mp-source-form" onSubmit={e => void submit(e)}>
          <input className="mp-input" type="url" placeholder="https://raw.githubusercontent.com/.../SKILL.md" value={url} onChange={e => setUrl(e.target.value)} required />
          {err && <p className="mp-error" role="alert">{err}</p>}
          <footer className="mp-dialog__foot">
            <button type="button" className="p2p-btn p2p-btn--ghost" disabled={busy} onClick={onClose}>取消</button>
            <button type="submit" className="p2p-btn p2p-btn--primary" disabled={busy || !url.trim()}>
              <Link2 size={14} aria-hidden />拉取并安装
            </button>
          </footer>
        </form>
      </div>
    </div>
  )
}
