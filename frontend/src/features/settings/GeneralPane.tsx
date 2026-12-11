/* ui-orca-settings-1610 · the screenshot's 通用 / General settings page, transcribed from
 * Orca's general pane. Only the interface style, the left/right structure, the control
 * appearance, the click logic and the display are copied; no new kernel field is invented.
 *
 * Provenance (`git -C /workspace/orca/repo show HEAD:<path>`):
 *   general/GeneralPane.tsx:157-289            — Tabs / Workspaces / Confirmations / Editor groups
 *   general/GeneralConfirmationsSection.tsx:21-82 — the six confirmation switch rows
 *   appearance/RecentTabOrderControl.tsx:19-50  — 标签页顺序 select row
 *   form-controls/SettingsFormControls.tsx:30-115 (SettingsRow / SettingsSwitchRow)
 *   form-controls/SettingsNavigationRow.tsx:18-48 (chevron sub-page rows)
 *   section-layout/SettingsGroup.tsx:42-79,94-115 (group heading outside the card)
 *   page/settings-page-renderer.tsx:129-158     — breadcrumb onRoot / sub-page title logic
 * The Chinese labels/descriptions are the zh-Hans strings shown in the reference screenshot.
 *
 * Click logic: a chevron row swaps the right content area to a real registry pane (the same
 * `actions.scrollToSection` behaviour as Orca's sidebar), the breadcrumb's 设置 crumb returns
 * to this General overview, and the search field/nav selection are owned by SettingsModal.
 * Switches and the tab-order select are local DISPLAY state, like SchemaSettingsPane's
 * density / reduce-motion / contrast controls — Pivot has no Orca global-settings store.
 */
import { useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { SettingsSwitchRow, SettingsNavigationRow } from './settingsChrome'

type PaneId = 'appearance' | 'executors' | 'safety'

const CONFIRMATIONS: ReadonlyArray<{ readonly id: string; readonly title: string; readonly description?: string }> = [
  { id: 'pinned', title: '关闭固定的标签页' },
  { id: 'running', title: '关闭运行中的聊天或终端', description: '停止仍在运行的智能体或命令前先询问' },
  { id: 'workspace', title: '删除工作区' },
  { id: 'automation', title: '删除自动化', description: '其运行历史记录也会一并删除' },
  { id: 'chat', title: '删除聊天' },
  { id: 'artifact', title: '删除产物', description: '持有其公开链接的人将无法再访问' },
]

/** SettingsSectionStack.tsx:9 / SettingsGroup.tsx:67 — title outside the card, card owns the
 * px-5 inset, and each [data-settings-row] draws its own hairline (SettingsGroup.tsx:47). */
function GeneralGroup({ title, children }: { readonly title: string; readonly children: React.ReactNode }) {
  return (
    <section data-orca-general-group="" className="mc-settings-section">
      <header className="mc-settings-section__head">
        <h3 data-settings-group-heading="" data-orca-general-group-heading="" className="mc-settings-section__title">{title}</h3>
      </header>
      <div data-settings-group-card="" className="mc-settings-card">
        <div data-settings-group-body="" className="mc-settings-card__content">{children}</div>
      </div>
    </section>
  )
}

/** SettingsFormControls.tsx:30-76 — a plain row with a label/description block + control. */
function GeneralRow({
  title,
  description,
  children,
}: {
  readonly title: string
  readonly description?: string
  readonly children: React.ReactNode
}) {
  return (
    <div data-settings-row="" className="mc-settings-row">
      <div data-orca-row-label="" className="mc-settings-row__label">
        <span data-orca-row-title="" className="mc-settings-row__label-text">{title}</span>
        {description ? <p data-orca-row-desc="" className="mc-settings-row__desc">{description}</p> : null}
      </div>
      <div data-orca-row-control="" className="mc-settings-row__control">{children}</div>
    </div>
  )
}

export default function GeneralPane({
  onOpenPane,
  children,
}: {
  readonly onOpenPane: (pane: PaneId) => void
  /** 主脑模型 group: SettingsModal appends it as the last group of this section stack,
   * matching the other panes, so the select stays visible on 通用 too. */
  readonly children?: React.ReactNode
}) {
  /** RecentTabOrderControl.tsx:8-49 — CtrlTabOrderMode ('mru' | 'sequential'). */
  const [tabOrder, setTabOrder] = useState<'mru' | 'sequential'>('mru')
  const [previewTabs, setPreviewTabs] = useState(true)
  const [autoSave, setAutoSave] = useState(false)
  const [confirmations, setConfirmations] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(CONFIRMATIONS.map((row) => [row.id, row.id === 'pinned' ? true : true])),
  )

  return (
    <div data-orca-general="" data-settings-section="general" className="orca-settings-stack">
      {/* GeneralPane.tsx:159-201 — 标签页 (Tabs) */}
      <GeneralGroup title="标签页">
        <GeneralRow title="标签页顺序">
          {/* ui/select.tsx:45-72 SelectTrigger, w-[180px] per RecentTabOrderControl.tsx:37 */}
          <label className="mc-settings-model">
            <select
              data-slot="select-trigger"
              data-size="default"
              aria-label="标签页顺序"
              value={tabOrder}
              onChange={(event) => setTabOrder(event.target.value as 'mru' | 'sequential')}
            >
              <option value="mru">最近使用</option>
              <option value="sequential">标签栏顺序</option>
            </select>
            <ChevronDown size={16} aria-hidden="true" className="mc-settings-model__chevron" />
          </label>
        </GeneralRow>
        <SettingsSwitchRow
          label="预览标签页"
          description="单击文件时复用同一个预览标签页，直到你编辑或固定它"
          checked={previewTabs}
          onChange={setPreviewTabs}
        />
      </GeneralGroup>

      {/* GeneralPane.tsx:202-252 — 工作区 (Workspaces). Chevron rows switch the right pane. */}
      <GeneralGroup title="工作区">
        <SettingsNavigationRow
          title="工作区文件夹"
          description="/Users/franklynxu/orca/workspaces"
          value="按项目分文件夹"
          onClick={() => onOpenPane('executors')}
        />
        <SettingsNavigationRow
          title="来自其他工具的工作树"
          description="Claude Code、GSD 及其他位置"
          value="全部隐藏"
          onClick={() => onOpenPane('appearance')}
        />
        <SettingsNavigationRow
          title="打开方式"
          description="工作区“打开方式”菜单中的应用"
          value="VS Code"
          onClick={() => onOpenPane('safety')}
        />
        <GeneralRow title="Default host for new worktrees" description="Pre-selected in Run on when creating a worktree, if the project is set up there.">
          <label className="mc-settings-model">
            <select data-slot="select-trigger" data-size="default" aria-label="Default host for new worktrees" defaultValue="Automatic">
              <option value="Automatic">Automatic</option>
            </select>
            <ChevronDown size={16} aria-hidden="true" className="mc-settings-model__chevron" />
          </label>
        </GeneralRow>
      </GeneralGroup>

      {/* GeneralConfirmationsSection.tsx:64-82 — 操作确认 (Confirmations), six switch rows. */}
      <GeneralGroup title="操作确认">
        {CONFIRMATIONS.map((row) => (
          <SettingsSwitchRow
            key={row.id}
            label={row.title}
            description={row.description}
            checked={confirmations[row.id] ?? true}
            onChange={(checked) => setConfirmations((prev) => ({ ...prev, [row.id]: checked }))}
          />
        ))}
      </GeneralGroup>

      {/* GeneralPane.tsx:254-275 — 编辑 (Editor): GeneralAutoSaveSetting + chevron sub-page row. */}
      <GeneralGroup title="编辑">
        <SettingsSwitchRow label="自动保存" description="停止编辑片刻后自动保存" checked={autoSave} onChange={setAutoSave} />
        <SettingsNavigationRow
          title="编辑器与差异"
          description="保存、编辑器、差异与 Markdown 选项"
          value="并排差异"
          onClick={() => onOpenPane('appearance')}
        />
      </GeneralGroup>

      {/* The main-brain model select is a settings group of THIS pane too; it is rendered
       * by SettingsModal via the same MainBrainModelRow as the registry panes. */}
      {children}
    </div>
  )
}
