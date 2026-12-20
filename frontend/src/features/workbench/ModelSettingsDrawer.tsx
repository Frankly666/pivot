/** Read-only Pivot2 context above the official frame. Selection and any
 * model catalog requests belong to the dedicated Settings page. */
import { ArrowUpRight, Cpu } from 'lucide-react'
import type { CatalogState } from '../../contracts/api'
import type { ScreenProps } from '../../registry/types'

const STATE_LABEL: Record<CatalogState, string> = {
  unverified: '目录未验证', verified: '目录已验证', empty: '目录为空', timeout: '刷新超时', unavailable: '目录不可用',
}

export default function ModelSettingsDrawer({ view, onOpenModelSettings }: Pick<ScreenProps, 'view'> & {
  readonly onOpenModelSettings: () => void
}) {
  const settings = view.settings
  const state = settings?.model_catalog?.state ?? 'unverified'
  const tone = state === 'verified' ? 'ok' : state === 'unverified' ? 'wait' : 'danger'
  return (
    <section className="model-drawer p2-model-drawer" aria-label="Pivot2 主脑模型">
      <div className="model-drawer__bar">
        <button type="button" className="model-drawer__toggle" onClick={onOpenModelSettings}>
          <span className="p2-model-drawer__icon" aria-hidden="true"><Cpu size={16} /></span>
          <span className="p2-model-drawer__labels">
            <span className="model-drawer__label">主脑模型</span>
            <span className="model-drawer__hint">前往设置</span>
          </span>
          <ArrowUpRight size={16} aria-hidden="true" className="p2-model-drawer__arrow" />
        </button>
        <span className="chip" data-tone={state === 'verified' ? 'done' : 'attention'}
          data-state={tone} role="status">
          <i className="p2-model-drawer__dot" aria-hidden="true" />
          {STATE_LABEL[state]}
        </span>
        <span className="model-drawer__value" title={settings?.model ?? undefined}>{settings?.model || '未选择'}</span>
      </div>
    </section>
  )
}
