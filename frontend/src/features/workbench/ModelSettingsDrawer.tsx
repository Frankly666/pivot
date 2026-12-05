/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__workbench__ModelSettingsDrawer.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:144 (data-act="set")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Pivot2 model picker: a collapsible parent region INSIDE WorkbenchModal.
 *  Non-modal by design (no backdrop, no aria-modal, no close button). It is
 *  Pivot2-owned parent content, never injected into the official iframe UI. */
import { useEffect, useState } from 'react'
import type { CatalogState } from '../../contracts/api'
import type { ScreenProps } from '../../registry/types'
import { Button } from '../../ui/primitives'

const STATE_LABEL: Record<CatalogState, string> = {
  unverified: '目录未验证', verified: '目录已验证', empty: '目录为空', timeout: '刷新超时', unavailable: '目录不可用',
}

export default function ModelSettingsDrawer({
  view,
  dispatch,
  expanded,
  onToggle,
}: ScreenProps & {
  readonly expanded: boolean
  readonly onToggle: () => void
}) {
  const settings = view.settings
  const catalog = settings?.model_catalog
  const [selected, setSelected] = useState(settings?.model ?? '')
  const [busy, setBusy] = useState<'refresh' | 'save' | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  useEffect(() => setSelected(settings?.model ?? ''), [settings?.model])

  const refresh = async () => {
    setBusy('refresh')
    setNotice(null)
    try { await dispatch.refreshModels() } catch { setNotice('刷新失败；原模型选择保持不变。') }
    finally { setBusy(null) }
  }
  const save = async () => {
    setBusy('save')
    setNotice(null)
    try { await dispatch.saveModel(selected); setNotice('已保存；下一条消息使用此模型，进行中的回合不变。') }
    catch { setNotice('保存失败；请刷新目录后选择已验证的模型。') }
    finally { setBusy(null) }
  }

  return (
    <section className="model-drawer" aria-label="Pivot2 主脑模型">
      <div className="model-drawer__bar">
        <button type="button" className="model-drawer__toggle" aria-expanded={expanded} aria-controls="model-drawer-panel" onClick={onToggle}>
          <span className="model-drawer__label">Pivot2 主脑模型</span>
          <span className="model-drawer__hint">{expanded ? '收起' : '展开选模'}</span>
        </button>
        <span className="chip" data-tone={catalog?.state === 'verified' ? 'done' : 'attention'}>{STATE_LABEL[catalog?.state ?? 'unverified']}</span>
        <span className="model-drawer__value">{settings?.model ?? '未选择'}</span>
      </div>
      {expanded ? (
        <div id="model-drawer-panel" className="model-drawer__panel">
          <div className="model-settings">
            <p>在官方工作台配置供应商后，返回此处刷新。仅保存已验证目录中的模型；新选择从下一条消息开始生效，重启后保留。</p>
            <div className="model-settings__controls">
              <label className="model-settings__picker">
                <span>Pivot2 主脑模型</span>
                <select aria-label="Pivot2 主脑模型" value={selected} onChange={(event) => setSelected(event.target.value)} disabled={catalog?.state !== 'verified' || busy !== null}>
                  {!catalog?.models.some((item) => item.id === selected) && selected ? <option value={selected}>{selected}（已保存，待重新验证）</option> : null}
                  {!selected ? <option value="">请选择模型</option> : null}
                  {catalog?.models.map((item) => <option key={item.id} value={item.id}>{item.id}</option>)}
                </select>
              </label>
              <div className="settings-row__actions">
                <Button disabled={busy !== null} onClick={() => void refresh()}>{busy === 'refresh' ? '刷新中…' : '刷新模型目录'}</Button>
                <Button tone="primary" disabled={!selected || catalog?.state !== 'verified' || busy !== null || selected === settings?.model} onClick={() => void save()}>{busy === 'save' ? '保存中…' : '保存选模'}</Button>
              </div>
            </div>
            <p className="model-settings__catalog-note">{catalog?.message ?? '目录加载中…'}</p>
            {notice ? <p className="model-settings__result" role="status">{notice}</p> : null}
            {view.error && view.connected ? <p className="model-settings__result" role="alert">{view.error}</p> : null}
          </div>
        </div>
      ) : null}
    </section>
  )
}
