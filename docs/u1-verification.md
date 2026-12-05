# U1 · 三个主组件对齐官方契约（验收）

| 项 | 内容 |
| --- | --- |
| 卡 | U1（前端泳道）；分支 `wip/u1`；worktree `pivot2-wt/u1` |
| 基线 | `3c10c5a`；提交 `0e25629`（未合并、未 push、未部署） |
| 权威 | Canvas「Pivot2 设计规范与组件库契约」；Figma `tMoJ5E4phqZVWlAPhZtMkh` 的 `62:239`、`205:2837`、`205:4098`、`205:4368`、`128:544`、`128:971`、`128:1496` |
| 门禁 | 本树 `bash scripts/done.sh` → `DONE 8/8`、`shape violations: 0`（`.artifacts` 外的日志副本：`/data/workspace/TencentProject/pivot/.artifacts/pivot2-goal/done-u1-final.log`）；`frontend_src_total` 3922/8000，`frontend_css_total` 732/2000，`frontend_css_files` 4/4 |
| 测试 | 前端 `48/48`（重写 `tests/m2-ui-design.test.ts` 覆盖 E5/弹窗/舱）；后端 `tests/test_m22_frontend.py` 断言同步到官方词表与色值 |

## 已实现

1. **主题与 token**：`styles/tokens.css` 换成 Official Light A（`#F6F6F6` / `#FFFFFF` / `#EAEAEA` / `#F2F2F3` / `#EEEEEE` / `#0C0D11` / `#636365` / `#8E8E90` / `#4A90FE`）与 Official Dark（`#171717` / `#1D1D1D` / `#242424` / `#272727` / `#2B2B2B` / `#CCCCCC` / `#9B9B9B` / `#6E6E6E` / `#396DCC`），两套语义色，组件无硬编码色值（F4）；主按钮 `--ink`，阴影安静多层，`--sheet-radius: 10px`；`data-theme` 仍只有浅/深，无「跟随系统」；字体 Inter / Noto Sans SC / JetBrains Mono，字重仅 400/500。
2. **状态图标**：新增 `ui/StatusIcon.tsx`，官方 Lucide 12px（`circle-dot` / `clipboard-check` / `message-circle` / `loader-circle` −360°/1s / `circle-alert` / `check` / `circle-x`），状态色只落在图标；P0/P1 显示（数字 0），P2 隐藏；短状态词拍板 / 验收 / 补充 / 进行中 / 受阻 / 已完成 / 已取消。
3. **任务卡（E5）**：静默宽精确 320；卡头一行 = StatusIcon + 状态字 + P0/P1 + 标题省略；两行均衡正文（省略、不折行、不孤字）；一个入口胶囊（批准 / 验收 / 回答 / 中断，只打开确认弹窗）；底栏 InputCapsule（回形针 + 输入 + 发送）。卡面无完整决策条、无重复审批按钮。
4. **确认弹窗**：Host 精确 320×240；打开时 underlay 304×224 @ (8,8) 压暗约 10% 冷调并隐藏正文/入口/底栏；sheet 298 宽、左右各缩 11、光学居中，top 40，高 152（批准类）/ 156（驳回/中断等），下方窥见 32/28；内部 TitleRow（标题 + 右上仅 ×）→ 紧贴的两行正文 → Footer（左下 InputCapsule 含回形针上传、右侧主 CTA）；无「取消」；危险标题仍用 ink，危险 CTA 发丝线+红字；变体覆盖批准/驳回/验收/中断/返工/澄清 × Light/Dark；同类操作的次级选择用 sheet 内文字切换，不新增按钮。
5. **底部输入舱**：单层浮动圆角胶囊（半径 20）；上方占位/输入，工具栏 `[+][主脑 ▾][工作机 ▾]…[圆形发送]`；两个选择器都可打开目录（`model.available.*` 偏好）并保存选择（`model.main` / `model.worker`），主脑另有官方工作台入口；无「停止」；除 Offline 外发送始终可点、新消息进入队列；状态字在胶囊外；Offline 静默禁用并替换为「控制面未连接，暂不可发送」；产品文案仅中文，无产品词标。
6. **词表**：详情/弹窗沿用 `lib/labels.ts` 的锁定词表（待批准 / 待验收 / 等你回答；批准执行 / 驳回 / 采纳 / 返工）；卡面改用官方短状态词。
7. **接线**：`AppShell.savePreference` 现在把返回整表写回 store；删除不再可达的 `ElapsedClock.tsx` 与 `useCardDrafts.ts`（G7）；`CardActionBar` 保留给详情/澄清横幅使用；卡片通过 `onRunAction` 执行最终动作。

## 已测试

- 真实 Chromium 1440×900 浅/深各跑一次（vite preview 4179 + 8441 真实数据）：`host 320×240`、`cardWidth 320`、`dockWidth 820`、零横向溢出、零 `console.error`（浅色 1 条历史报告 404 单列）、零停止按钮、31 个 12px 状态图标、31 个 InputCapsule、工具栏正好 `[+][主脑][工作机][发送]`。
- 用 DOM 注入复核 sheet 几何：`sheet {x:11,y:40,w:298,h:156}`、`underlay {x:8,y:8,w:304,h:224}`、约 10% 冷调压暗、上下窥见为 40/28。
- 前端 `48/48`，后端 `unit` / `accept 10/10` / `touch 6` / `layer` / `writes` 全绿。

## 第二轮迭代（用户截图反馈后）

- 主页去掉「把注意力，留给重要的决定。」hero、副标题与空态；默认只留两列「待拍板」「进行中」，已完成/已归档合并进一个默认收叠的「归档」区（点开才渲染卡片，顶栏筛选仍可直达单列）。
- 卡片按标本图重排：状态头（`StatusIcon` + 短状态词 + P0/P1）→ 独立标题行 → 两行次级正文 → 入口胶囊 → 底栏 InputCapsule；标题与正文分离，正文用弱化灰，标题用正文色，字阶与间距对照 `07 · 任务卡片 E5`。
- 卡片改为内容自适应高度（静默态约 167–175，不再固定 240），只有打开确认弹窗时 host 才变 320×240，避免卡面大片空白。
- 去掉遮住卡片底栏的 `.scroll` 渐隐 mask；`favicon.ico` 的 500 用 `data:` 空图标消除。
- 复验：真实入口浅/深 `22/22`（零 hero、恰好两列、归档收叠、展开有卡、卡宽 320、结构顺序、底栏可见、零溢出、零 console.error、零非 2xx）；门禁 `DONE 8/8`、`shape violations: 0`；前端 48/48。迭代提交 `00f13bf`，dist 已替换到真实入口。

## 第三轮清理（用户截图所指）

- 删除首页顶部的「等待回答」任务无关澄清横幅及其组件、状态、执行回调与全部 `mission-clarify*` 样式；首页现在只有两列、归档折叠、顶栏与底部输入舱。
- 门禁 `DONE 8/8`、shape 0、前端 48/48；真入口浅/深复验 `12/12`（零 hero、零横幅、两列、归档收叠、零溢出、零报错）；截图 `clean-light.png` / `clean-dark.png` 见 pivot 仓 `.artifacts/pivot2-goal/`。提交 `3e8de3f`，dist 已替换。

## 已知偏离（先说明，不悄悄改）

- **词表分层**：规范锁定词表为待批准/待验收/等你回答，规范页的测量词表与 Board B/C 卡头用短词拍板/验收/补充/进行中/受阻/已完成/已取消。实现按「卡头用短词、详情与弹窗用锁定词表」两套并存，这是词表冲突的取舍，未改任何官方尺寸或造型。
- **次级操作入口**：静默卡只有一个入口胶囊，因此同类门禁的其他决策（如批准旁的驳回）放在弹窗内的小文字切换，不是第二个卡面按钮。
- **工作机模型选择**：官方要求必须能选主脑模型和工作机模型，内核尚无 `GET/PUT /executor-profiles`（ADR-0005 §9 仍在 W-1/W-3），此处用现有 `GET/PUT /user/preferences` 存 `model.main` / `model.worker` 与 `model.available.*`，目录为空时显示「暂无可选模型」，主脑仍可打开官方工作台刷新目录。内核上线后需切到档案接口。
- **回形针上传**：卡与 sheet 的 InputCapsule 有回形针按钮，但卡内上传与消息提交尚未接线（内核卡片动作不携带附件）；为满足「不要发明功能」，按钮不做假交互。
- **任务卡高度**：官方静默卡没有明确高度，这里固定 `card__host` 240 与确认态共用，避免打开弹窗时布局跳动；宽度严格 320。
- **滚动遮罩**：任务墙 `.scroll` 的渐隐 mask 会在贴近底部时淡出卡片底栏（视觉复核里确认过），属既有墙布局行为；sheet 本体像素级符合规范，未改墙结构。
