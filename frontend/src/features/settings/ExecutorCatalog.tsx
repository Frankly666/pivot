/** Catalog panel: Multica CompactRuntimeRow chrome; painted fixed panel (not Mantine Drawer). */
import { useEffect } from 'react'
import { createPortal } from 'react-dom'
import ExecutorAgentIcon from './ExecutorAgentIcon'
import { CATALOG_GROUPS, EXECUTOR_CATALOG, type ExecutorCatalogEntry } from './executorCatalog'

interface Props {
  readonly opened: boolean
  readonly added: readonly string[]
  readonly onClose: () => void
  readonly onJoin: (entry: ExecutorCatalogEntry) => void
  readonly onSelect: (id: string) => void
}

/** Vitest fake DOM cannot host createPortal well; live browser portals to body so overflow parents do not clip paint. */
const PORTAL_TO_BODY = import.meta.env.MODE !== 'test'

export default function ExecutorCatalog({ opened, added, onClose, onJoin, onSelect }: Props) {
  useEffect(() => {
    if (!opened) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [opened, onClose])

  if (!opened) return null

  const panel = (
    <div className="worker-catalog settings-exec-catalog" data-mc="worker-catalog" role="dialog" aria-modal="true" aria-label="选择其他工具类">
      <button type="button" className="worker-catalog__scrim" aria-label="关闭目录遮罩" onClick={onClose} />
      <aside className="worker-catalog__panel" data-mc="worker-catalog-panel">
        <header className="worker-catalog__header">
          <h2 className="worker-catalog__title">选择其他工具类</h2>
          <button type="button" className="worker-icon-btn" aria-label="关闭目录" onClick={onClose}>×</button>
        </header>
        <div className="worker-catalog__body" aria-label="工具类目录">
          {CATALOG_GROUPS.map((group) => (
            <section className="worker-catalog__group settings-exec-catalog__group" key={group.key} aria-label={group.label}>
              <div className="worker-catalog__group-title settings-exec-catalog__group-title">{group.label}</div>
              {EXECUTOR_CATALOG.filter((entry) => entry.group === group.key).map((entry) => {
                const isAdded = added.includes(entry.id)
                const isSoon = group.key === 'magpie-soon'
                const actionLabel = isSoon ? '即将支持' : (isAdded ? '已加入' : '加入')
                return (
                  <button
                    type="button"
                    className={`worker-catalog-row settings-exec-catalog__row${isSoon ? ' is-soon' : ''}${isAdded ? ' is-added' : ''}`}
                    key={entry.id}
                    data-class={entry.id}
                    aria-pressed={isAdded}
                    disabled={isSoon}
                    onClick={() => {
                      if (isSoon) return
                      if (isAdded) { onSelect(entry.id); onClose(); return }
                      onJoin(entry)
                    }}
                  >
                    <ExecutorAgentIcon executorClass={entry.iconKey} size={20} className="worker-mark-20" />
                    <span className="worker-catalog-row__text settings-exec-catalog__row-text">
                      <b>{entry.label}</b>
                      <span>{isSoon ? 'worker 适配准备中' : (isAdded ? '已加入' : '可接入 worker')}</span>
                    </span>
                    <span className="worker-catalog-row__action">{isAdded && !isSoon ? '查看' : actionLabel}</span>
                  </button>
                )
              })}
            </section>
          ))}
          <p className="worker-catalog__note settings-exec-catalog__note">
            加入后可用「一键配置本机」写入 Magpie 并登记 worker；「即将支持」的类不会登记 worker。
          </p>
        </div>
      </aside>
    </div>
  )

  if (PORTAL_TO_BODY && typeof document !== 'undefined' && document.body) {
    return createPortal(panel, document.body)
  }
  return panel
}
