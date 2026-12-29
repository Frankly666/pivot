import { BadgeCheck } from 'lucide-react'
import type { MarketplaceItem } from '../../contracts/marketplace'
import { MarketplaceCover } from './MarketplaceCover'

function formatCount(count: number | null): string {
  if (count === null) return ''
  return count >= 10_000 ? `${(count / 10_000).toFixed(1)} 万次安装` : `${count} 次安装`
}

export function MarketplaceCard({
  item,
  categoryLabel,
  busy,
  onInspect,
  onInstall,
}: {
  readonly item: MarketplaceItem
  readonly categoryLabel: string
  readonly busy: boolean
  readonly onInspect: (item: MarketplaceItem) => void
  readonly onInstall: (item: MarketplaceItem) => void
}) {
  const missingEnv = item.env_keys.filter(k => !item.env_status[k])
  const ctaText = item.installed
    ? (item.update_available ? (item.update_hold_reason ? '审核更新' : '更新') : '已安装')
    : (item.review_required ? '审核并安装' : '安装')

  return (
    <article className="mp-card" data-mp-card={item.id} data-installed={item.installed ? 'true' : undefined}>
      <button type="button" className="mp-card__cover-btn" aria-label={`查看 ${item.name} 详情`} onClick={() => onInspect(item)}>
        <MarketplaceCover item={item} />
      </button>
      <div className="mp-card__body">
        <div className="mp-card__head">
          <strong title={item.name}>{item.name}</strong>
          {item.verified && <BadgeCheck size={14} className="mp-verified" aria-label="官方校验" />}
        </div>
        <div className="mp-card__sub">
          <span>{item.publisher}</span>
          <span>·</span>
          <span>{item.install_count !== null ? formatCount(item.install_count) : item.catalog_name}</span>
        </div>
        <p className="mp-card__desc">{item.summary}</p>
        <div className="mp-card__tags">
          {item.kind === 'plugin' && <span className="mp-tag">工作流插件</span>}
          {item.permissions.slice(0, 2).map(p => <span key={p} className="mp-tag">{p}</span>)}
          {missingEnv.length > 0 && <span className="mp-tag is-warn">需配 Token</span>}
          {item.update_hold_reason && <span className="mp-tag is-warn">升级待审</span>}
        </div>
      </div>
      <footer className="mp-card__foot">
        <span className="mp-cat-chip">{categoryLabel}</span>
        <button
          type="button"
          className={`mp-cta${item.installed && !item.update_available ? ' is-installed' : item.review_required ? ' is-review' : ' is-install'}`}
          disabled={busy}
          onClick={() => {
            if (!item.installed && !item.review_required) onInstall(item)
            else onInspect(item)
          }}
        >
          {ctaText}
        </button>
      </footer>
    </article>
  )
}
