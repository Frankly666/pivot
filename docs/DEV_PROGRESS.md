# Pivot2 升级开发实时进度账本

> **维护纪律（强制执行）**
> 进场先读本文件，每完成一个子模块立即回写状态勾选与精简流水，严禁攒到阶段末补记。完整设计见 `docs/three-layer-orchestration-plan.md`，常驻规矩见仓库根目录 `AGENTS.md`。

## 2026-12-20 · 全前端重构与同环境验收

- [x] 在 `feat/pivot-unified-ui` 以 `ee07226f` 为基线完成入口、状态、接口、样式和测试盘点。详见[产品地图与验收记录](frontend-rebuild-20261220.md)和[逐项证据](../visual-audit/20261220/README.md)。
- [x] 重构导航、连接状态、搜索、看板、本地待办、快捷派发、任务抽屉、对话、报告、流程线与代码改动区。把心跳和调度就绪分开显示，保留原就绪规则与提交协议。
- [x] 统一插件、工具、计划、日常、反馈、设置、执行器与模型、Worker、引导、更新和工作台的状态展示与操作反馈。修复极窄屏设置正文被挤压、优先级图标被遮挡、待办新建入口被列头覆盖。
- [x] 基线和前三版均用独立冻结包连接同一真实验收环境，分别完成只读研究任务并回查执行会话。基线首次检查发生误暂停，已恢复并确认，作废该轮。重跑及后续独立检查启用浏览器写保护。
- [x] RC3 工程检查通过。补充可访问性扫描和实点仍发现机器操作被输入框盖住、两处可见名称与读屏名称不一致。保留失败记录并继续修复。
- [ ] 发布阻塞。服务端 0.0.6 的多项 GET 返回 404 或 403，Worker 缺少新版调度声明。Dot 高风险复审属于内部代码质量记录，不是产品发布依赖，也不单独阻止部署。未上线或更新服务。

## 2026-12-19 · 独立窗口、状态栏与导航细节

- [x] 在「设置 → 外观」提供独立窗口和安装指引。普通内网 HTTP 可尝试临时窗口，支持安装的浏览器通过清单启动同源 `/pivot2/`。沿用原鉴权和更新流程，无离线缓存。发布脚本的 `web_files` 已核对清单与三种尺寸图标。
- [x] 对照 Orca 的 AppRailFrame 和 AppRailButton 调整桌面导航。栏宽 40px，图标 15px，描边 1.75，选中底块 28px。触控设备保留至少 44px 点击区。更新和下载共用下方工具区位置，进度只展示已核验比例。修正中等宽度下旧样式导致的裁切。
- [x] 桌面状态栏高 25px，显示连接、暂停、在线节点和主脑默认模型。宽度不超过 900px 或高度不超过 500px 时隐藏。当前没有可用的剩余额度接口。
- [x] 本机向导以配置后的只读心跳确认接入，旧心跳不会触发成功。向导复查后即时更新底栏，避免等待周期刷新。隔离样本已复现并修复状态不同步。受管接入仍限已安装 Claude Code 的受信控制主机。
- [x] TypeScript、Vitest 78 文件 757 项、生产构建通过。仍有既有的 LightningCSS 规则兼容和大分块警告。未提交、推送、发布或操作在役服务。
- [x] 隔离 Chromium 正常配置下可见「安装 Pivot」，清单和安装资格均无报错。临时窗口打开原站 `/pivot2/`，无来源参数与 opener。7 组视口复核鼠标、触控和短窗更新入口。211 个页面状态未发现横向溢出或脚本异常，80 次 axe 扫描无命中。合并本机接入与局部截图后，255 张图汇总到工作区 `visual-audit/pivot-window-overview.png`。任务、更新和心跳均为模拟数据，未执行系统安装、Safari 真机、在线派单、真实终端或生产重启验证。

## 2026-12-19 · 第二轮视觉重构（进行中）
- [x] 基线确认：`feat/pivot-unified-ui` HEAD `f2d3305b72af8a8cad017689b959feb587581c18` 已包含 `feat/pivot-visual-polish` 与 `feat/onboarding-and-security` 的合并提交，工作树初始干净。
- [x] 合并基线类型检查、生产构建和 Vitest 通过，结果分别保存在 `frontend/.audit-baseline/`。
- [x] 任务详情与流程线接入统一进度摘要，明确阶段、动作、耗时、节点、工具、结果、失败、断线和暂停状态，保留原接口与布局。
- [x] 补充语义颜色角色，普通卡片去除阴影，保留弹窗和菜单的脱离页面阴影，降低材质 A 的透明和模糊强度。
- [ ] 待完成：全量回归、浏览器矩阵、axe 独立扫描、最终截图与交付报告。

## 2026-12-19 · Worker 接入与 Orca 风格细节优化
- [x] Worker 向导区分控制面断线、检查失败、工具缺失、模型缺失、节点未上报和已接入状态。
- [x] 本机配置使用接口返回的 `worker_id` 和心跳时间持续复查，首个有效心跳后显示已接入 Pivot。补充 `online_unverified`、断线、缺模型和最终状态测试。
- [x] 视觉细节参考 Orca 收敛为黑灰色层级，统一边界、文字层级、设置行、开关、聊天输入框和气泡焦点表现，保留现有布局和主题差异。
- [x] 验证：定向 46 项、全量 Vitest 745 项、TypeScript 类型检查和生产构建通过。构建仍有既有 LightningCSS 规则和大 chunk 警告，未在本轮扩大处理范围。

## 2026-12-19 · 前端视觉精修（独立工作树）
- 基线 origin/main d7a0c222。生产构建后用隔离样本录制 Chromium 桌面、手机、平板、三种材质与主题、云端及本机视图，证据保存在工作区 visual-audit/before。完成导航专用矢量和优先级图形初版，待复验。
- 调整材质、明暗色阶、边线、焦点和导航反馈，合并重复弹层与侧栏样式。保留三套材质、配色、密度和字体偏好。
- 首轮浏览器复审后修订等待、更新、列计数、聊天阅读色和输入控件，统一设置分组、计划、插件、反馈和工具箱边线。开始复查焦点及遮挡。
- 第二、三轮复查修复禁用发送色、浮层与下方按钮残留点击区、更新下载态和 Worker 选择器读屏名称。恢复移动端专属列底混色。最终矩阵和工程检查进行中。
- 补齐窄平板设置页、反馈附件触控区、任务读屏名称。追加本机隔离 SSE 断开与恢复、浏览器原生缩放、前端构建切换与回滚、带执行记录的任务样本。回合时长和节点行的名称修正后复测。
- 完成前端视觉精修开发自查并整理交付报告。独立工作树 feat/pivot-visual-polish 基于 origin/main d7a0c222。新增 RailIcons 并调整导航、看板、对话、设置、执行器、工具技能、反馈、定时、插件和更新的视觉与可访问性细节，保留现有布局、入口顺序、功能、主题、材质、密度和字体配置。生产构建后完成 843 组主矩阵、105 组专项成对截图及 22 张新版操作记录，报告将主业务界面对照计为 916 组，另列 32 组隔离组件与嵌入样本。覆盖 11 个视口、浅暗主题、三种材质、原生 80%/125% 缩放、2x、流式断线恢复和更新回滚模拟。新版 296 次 axe 扫描无命中，页面错误 0，TypeScript、Vitest 74 文件 733 项、更新 Node 测试 12 项、两个隔离 E2E 套件 151+22 项通过。已追加真实鼠标发送按钮复测，修复通用 daily 悬停规则覆盖发送背景的问题。报告五页的本地链接、图片、筛选、锚点、手机横向检查均通过。性能仅代表本机隔离 Chromium，不作生产结论。未覆盖 Windows、Safari/Firefox、真机刘海、完整读屏、真实认证与远程 Magpie、在线 Worker/终端、生产更新重启、长时疲劳测试和第三方独立验收。未操作生产数据、推送、合并、标签或发布。

## 首次使用与访问安全 · feat/onboarding-and-security

- [x] 提交前验收。TS 和生产构建通过，Vitest 739 项通过，Python 组合 353 项通过，Linux 认证 82 过 2 跳过，安装 132 过 12 跳过。独立 PostgreSQL 上的 Chromium 三项通过，Nginx 与真实内核入口联测通过。扩展发布集合 268 过 6 失败，同样六项已在 d7a0c222 独立导出副本复现。详见 docs/onboarding-and-security.md。未合入、未部署、未发布。

- [x] 修复手机端实点完整派活后被遮挡的定位，展开时聚焦真实输入框，收起后定位日常对话。390×844 深色 Chromium 实点通过 8 站、改密与重启重登。

- [x] 浏览器实测覆盖空目录、已授权的官方 Magpie 管理台、下载配对、桌面任务、移动端跳过与暂停、改密和关闭、重启登录、本机恢复后已有数据保护。Linux 容器用 PostgreSQL 16 复验云端认证 81 过、2 跳过。

- [x] 安全联动。内网 Gateway 缺少访问存储即拒绝启动。经批准的 Magpie 复用服务器官方会话，其他关联入口默认关闭。更新确认绑定设备，接入码签发专用只读身份且不能下载历史文件。

- [x] 引导视觉精修首轮。欢迎页去掉点阵与卡片，用单次协作动画和留白明确焦点。引导保留暂停位置，文本派发重试复用原编号，报告使用受限 Markdown。

- [x] 受限文本任务已接通云端主脑、任务账本、只读执行机和报告上传。确认单句文案未满足回执要求，保留证据校验并改用核算任务。引导复用模型签名和节点报告。

- [x] 基线为 origin/main d7a0c222。专用内网入口保留 UID 与同源检查，新增本机一次性确认、密码与设备配对、撤销和离线恢复。部署基座有变更，禁止按旧版普通网页更新发布。


## 2026-12-19 · 页面反馈批量闭环与 v0.1.33 发布候选

- [x] 13 条页面反馈的实现、真实浏览器取证与多轮专家审查已完成；输入/优先级弹窗、四列布局与暗色列底、侧栏/更新入口、工具与技能、Worker/Agent 引导、云端 Daily、反馈处理链、纯图发送、能力授权与 HTTP 哈希均在本次候选内。
- [x] Dot `D34-r6` 最终复审为 **READY**，明确放行合入 `main` 并进入 `v0.1.33` 普通热更新发布；Hy4 独立复验后端 7 模块 260 passed、前端 733 passed、真实浏览器常规 151/151、Daily 恢复 40/40，类型检查、生产构建、ruff 与 `git diff --check` 均通过。
- [x] `native-previous.json` 固定 `v0.1.32`，旧 `update-baseline` 已删除；foundation、迁移和依赖锁未改。原始反馈与桌面/手机、明暗主题修复证据保留在 `.feedback-evidence/20261219/`。
- [ ] 下一步：提交当前候选，合入 `main`，完成 `v0.1.33` 受保护标签构建、三项隔离验收、不可变 Release 发布与生产页面热更新入口回读；生产实例由用户本人点击更新。

### 2026-12-19 · 发布验收基线读取修复

- `v0.1.33` 的受保护构建 `50434475687` 首次成功，但隔离验收在主机测试前停止：正式源码包按设计不内嵌 `install/pivot.py`，验收脚本却错误要求该成员，因此没有创建 Release。
- Dot `D36-r1` 给出最小契约：从固定前序提交读取 `install/pivot.py` Git blob，并按已验前序源码包 manifest 的大小与 SHA-256 绑定；保留完整安全 tar 扫描，不回退当前工作区、不自动取回。Hy4 独立复验 115 passed、ruff 与 `git diff --check` 通过，并用线上 `v0.1.32` 包实测得到 219497 字节且摘要一致。
- `v0.1.33` 标签已占用且不可移动；下一版 `v0.1.34` 只包含本次发布验收工具修复，反馈功能、foundation、迁移与依赖锁均不变。

## 当前环境与基线快照

- **最后更新时间** `2026-12-13`
- **工作仓库与分支** `/Users/franklynxu/pivot2-codex/pivot-agent-console`，分支 `feat/dialog-orca-thinking-frontend-rework-83b93136`（基线 `54502e17`，阶段一和本轮改动随 3.5 进度提交保存在本地分支，未合并、未推送、仅本地预览）
- **本地常驻预览** `http://127.0.0.1:19127/pivot2/`（守护脚本 `.artifacts/pivot-check/server-daemon.py`，根目录 Python 包与 frontend/dist，本地 Magpie `127.0.0.1:3425` 仅放行 `workbuddy/hy4std` 与 `workbuddy/hy4flash`，保留 Linux 节点 `pivot2-hy4-local`，新增只读 `pivot2-hy4-{a,b,c,d}`，测试库 webtest 0003）
- **当前所处阶段** 3.9 核心可靠性整改与 Super Agent 联合优化，3.8 独立验收未通过。
- **当前工作** 开发自查，证据根 .artifacts/pivot-check/review-3.9/b01/，未经独立复验禁止放行。

## 智能问题反馈中心 · 本地开发自查
- [x] 反馈收件箱与接口。pivot_ledger/feedback*、pivot_app/feedback/{api,contracts} 首次提交事务建独立表，保留 0003，按浏览器隔离原图与原文。依据 .artifacts/pivot-check/feedback-center/constraints.txt，临时库并发及恢复通过。
- [x] 后台处理。pivot_app/feedback/{analysis,github,runtime} 固定 hy4std、按目录读图、分阶段租约重试、私库校验及 Issue 回查。模拟超时和跨仓拒发验证通过，发布默认关闭。
- [x] 桌面反馈入口。registry/RailActions、plugins/feedback、contracts/feedback 与 KernelTransport 支持粘贴、拖入、多图预览、回执和历史。backend2.log 后端 17 过及并发重跑 3 过。
- [x] 自查。证据目录 type.log、frontend-all.log、build.log、browser.log、live.log 显示前端 340 过、类型及构建通过，隔离 Chrome 明暗 2x 完成粘贴和回执，合成描述经本机混元返回六字段。独立验收待办。
- [x] 经用户授权新建私库 Frankly666/pivot2-feedback 并推送独立增量 f04db2b，补丁应用检查通过。issue.log、verify-issue.log、resolved.log 核实唯一合成 Issue #1 已关闭并回流。原项目未推送、未部署，业务发布保持关闭。

## 阶段 3.9 · 2026-12-13
- [x] 3.9.1 基线、历史复算与回执。pre/checks/receipt 3 败，guard.py 改用 receipts.py 核验工作事实和依据，同租约可补正。待复验外语、改写和交付清单。
- [x] 3.9.2 交付与撤销。requirements、delivery、coordination、withdrawal 绑定报告正文、修订与整句授权，拒绝反向撤销。复现 pre/checks/core、race2，开始 q1 对照。
- [x] 3.9.3 q2 已通过回执、交付、撤销原例。补充 routing、forward 原卡收件箱，dependencies 多源、history 逐项回退、memory 原文与 0003 预检。q3 验证损坏来源和重启。
- [x] 3.9.4 q3 复验退出 0，五处约束重启后均在投影。桌面 followColumn 跟随布局，三处插件断言比较内置相对顺序。Darwin 改进进程组与安装 PID 读取，测试沿用原断言，待冻结回归。
- [x] 3.9.5　补强交付范围、工作事实与版本校验，修正模拟回执、清理竞态和随机码文案误报。b01/c1/probes 9 个失败及三项 pytest 失败已在 q4 通过。单/双作业降级 23514 拒绝，tests/test_scope_rollback.py 比对全字段一致。
- [x] 3.9.6　卡内 lookup、全局幂等转交、多父件汇总及门禁补源契约已写 docs/contracts/coordination-3.9.md。q5 Darwin 去除新依赖、q6 真实账本握手通过；c1 重启青峦两源 3/3 哈希一致，L15 正确。c2 候选 312cdcee 待全回归。
- [x] 3.9.7　c2 扩展范围检查误把“给我”当作交付范围，c2/probes 复现后已修，q7 通过。A3 保留拒绝占位回执、增加同租约补正，A4/5 提供核查事实。c3 候选 17f1d9ac 干净副本已启。c1 主业务导出中断，offline 只读核回 25 件。
- [x] 3.9.8　补正文范围、指定精度与代号，修复否认写入误伤、混合历史只返回单卡和测试 PID 竞态。q8–q10 过，c4 ce28a45a 冻结。c1 SA 被宿主时限中断不计分，完整真实模型改主控驻留、混元只读复算。
- [x] 3.9.9　c4 工程 448 过 3 跳，桌面缩放、合法中插加载 340 通过。c4/probes 六个补测失败，已限制方位映射、核验分范围正文和事实依据，并让有成果但未交齐的只读卡限轮补办。q11 暴露清单对照误拒，已修，c5 8227c202 开始全回归。
- [x] 3.9.10　c5 干净副本 454 过 3 跳，HTTP 10、OpenAPI 7、Linux 11+4、前端 336、中插加载及尾插各 340、桌面 24 组过。join 4 和补充恢复 3 过。结构门禁、React peer、原 guard38 六败及迁移原预期一败保留。冻结后并行反馈文件未纳入，crosscheck-scope 核对 50/50。
- [x] 3.9.11　c5/live/long 首跑白杨 17 箱 BY-472 及重启回顾正确。青峦首轮租约恢复后协调耗尽，保留 waiting 快照，manual/ 在原卡确认一次，双节点并行后实收 2 源，3 件下载一致，统一报告 2170、1350、84%。计人工。

## 阶段 3.7 · 2026-12-13
- [x] 3.7.1 R36-01/11 交付凭据与撤销。delivery、placement、coordinator 按卡锁复核，原失败见 pre。stages/control、pending、closed 分组 23、3、2 通过。下一步压缩与恢复。
- [x] 3.7.2 R36-02/03/06 分段压缩与同租约补正、失败汇总复用原回合。stages/panel 12、r36long 6、reliability 15 通过，recovery 31 通过 1 环境跳过。继续依赖与检索。
- [x] 3.7.3 R36-04/05 依赖绑定、Worker 校验与按目标查询。pre/relay 原版失败 3 项，更新旧附件夹具明确保留在途作业后 stages/relay2 63 通过。继续工程与桌面。
- [x] 3.7.4 R36-07/08/09/10 稳定滚动、对齐依赖、探针下沉和扩展断言。stages/wheel 6 组无跳变、extension 342 通过，engineering 40 与 probe-final 24 通过。全量门禁见候选自查。
- [x] 代码候选 `c3de4299`，桌面抽屉对齐两列。独立归档前端 336/336、扩展 342/342、HTTP 10/10、OpenAPI 7/7，pytest 385 过 7 败 3 跳过，Linux 专项通过。结构门禁退出 1，原变体保留两项失败。
- [x] 真实候选两个隔离环境最终 10 卡完成，3 卡人工续办，13 份报告核验一致。证据与冻结哈希见 `.artifacts/pivot-check/review-3.7/`，未部署、未推送。

## 后续待办 · 待用户试用验证

以下三项由用户先试用，勾选表示已验证。等用户反馈并明确安排后再开发。

- [ ] **AI 自主工作能力** — 只给出目标，观察系统能否自行拆分任务、选择技能和执行机、处理异常并汇总结果。记录哪些步骤仍需手动指派或反复催办。
- [ ] **长期记忆与个人工作上下文** — 隔天继续同一项目，检查系统能否记住工作习惯、历史决策和未完成事项。变更要求后，核对它是否按最新决定执行。
- [ ] **真实日常使用体验** — 把平时交给其他 AI 的工作放到 Pivot2 里实际试用，记录操作麻烦、结果不放心或需要反复解释的地方，以及希望它怎样处理。

## 阶段 3.5

- [x] 3.5.1 四个独立验收阻塞项整改
- [x] 3.5.2 全量回归及失败归因
- [x] 3.5.3 长期运行与异常恢复验证
- [x] 3.5.4 工程版本收口
- [x] 3.5.5a 桌面视觉基线与设计规范
- [x] 3.5.5b 一级导航与图标重新设计
- [x] 3.5.5c 独立日常对话空间
- [x] 3.5.5d Agent 配置及安装引导
- [x] 3.5.5e 全站视觉一致性与体验精修
- [x] 3.5.5f 明暗双主题截图与亲自视觉复核
- [x] 3.5.6 完整回归及独立复验准备

---

## 3.5 开发自查入口

- [开发复核说明](review-3.5.md) · [本机证据索引](../.artifacts/pivot-check/review-3.5/README.md)。正式源码为仓库根目录，旧隔离内核仅用于回退。

## 3.4 及之前的历史复核入口

- [开发自查与已知边界](../.artifacts/pivot-check/p2/README.md)　[证据包](../.artifacts/pivot-check/p2/regression-evidence.zip)　[隔离内核源码包](../.artifacts/pivot-check/p2/kernel-source.zip)。`.artifacts` 为 Git 忽略目录，仅在本机可见。
- 标准卡 `tsk_69ec1889e6134c`，Flash 卡 `tsk_d04d1229cb344a`，界面接管 `tsk_fd15a29b7d6b44`。预览有 8 卡，含原 3 卡。手册示例未装入工作流目录，测试技能 `p2-ratio` 已保留。
- 历史失败、修正与复测分别保留，最终浏览器数据以 `p2/desktop/metrics.json` 和 `p2/screens2.log` 为准。测试范围见 `p2/final-pytest.log`、`p2/last-audit.log`。原始 Linux 容器保留现场，末轮 Worker 短超时和路径归一化更新需在新进程验证。

## 已就绪前置基础（上一轮已验证并运行于 `19127`）

- [x] 修复 macOS APFS 大小写冲突（`taskFlow.ts` 迁移至 `taskFlowModel.ts`）
- [x] 全工作区铺满式 Orca 风格设置页、执行器原位展开配置与节点在线标签
- [x] 左侧栏底部快捷派活输入框
- [x] 明暗双主题高清矢量品牌图标与 favicon（`frontend/public/images/pivot-icon.svg`、`MulticaChrome.tsx`）
- [x] `TaskBrief`、`OrcaChatHost`、`OrcaChatTranscript` 摘要截断、行内代码换行与空白思考行打磨（`typecheck`、`workspace-flow.test.ts` 8/8、Playwright 明暗 2x 截图与混元 4 实机追问已通过）

---

## 阶段一 桌面 Web 核心体验与界面重构（主控 6.3 Astra）

- [x] **1.1 恢复 Multica 多列纵向看板** 移除 `MissionControlStage.tsx` 空列过滤与 `workspace.css` 宽网格覆盖，四列常驻并排纵向堆叠
- [x] **1.2 单任务面板顶部「对话 / 流程线 / 终端」标签 + 严格单任务隔离** 移除跨任务「上游 / 后续」串联跳转
- [x] **1.3 Agent HUD 风格纵向分支流程线** 重写 `TaskFlow.tsx` / `taskFlowModel.ts`，实现左侧主干 + 彩色平滑贝塞尔分支、节点图标、耗时胶囊、挂载 Skill/MCP 徽标、探针拦截高亮、节点终端入口、筛选栏与展开明细
- [x] **1.4 Super Agent 输入框任务模型胶囊** 接入轻量模型选择器，先接通 `preference/model.worker`
- [x] **1.5 Group Bot 非阻塞连续发言体验** 解除 `OrcaComposer` 在 `working` 态下的输入锁定，分离发送与停止键，支持连发乐观入队
- [x] **1.6 前端插件注册表收口 + 设置页「工具与技能」插件化接入** 收口 `frontend/src/registry/plugins.ts`，迁移 Orca `BotSkillsSection` / `BotToolsSection` 样式并接通 `/api/v1/user/capabilities`
- [x] **1.7 轻量化高质感终端视图** 重构 `XtermHost.tsx` 并收拢进单任务 `终端` 标签，支持按需懒加载、WebGL 加速、Orca 明暗主题色板与仿 CMUX 极简顶栏
- [x] **1.8 沉淀前端插件规范** 创建面向 AI 阅读的 `docs/PLUGIN_DEV_GUIDE.md`（先完成内核冻结区清单与前端插件最小模板及校验命令）
- [x] **1.9 阶段一验证与 `19127` 本地体验** 免费混元 4 跑完 `typecheck` / 单测 / 构建 / 规矩巡检 / Playwright 明暗 2x 截图，6.3 Astra 看图打磨通过后交用户体验

---

## 阶段二 内核三层底座、防爆上下文、探针与终端升级（新会话 6.3 Astra）

- [x] **2.1 Alembic 数据表迁移** 演进 `tasks`、`jobs`、`messages`、`gates`、`events` 字段与新索引（含并行 Worker 下的 `jobs` 与 `gates` 唯一索引细化）
- [x] **2.2 内核 6 项关键底座加固** 按 `(session_id, task_id)` 下沉串行锁、打通 `pivot_loop` 并透传思考事件、解耦 `Job` 与 `Task` 终态并持久化唤醒标记、停用旧跨任务级联取消、补齐整卡批量取消与协调代理最大唤醒轮次熔断、补充 SSE `epoch` / `resync_required` 与 WebSocket CSP 放行
- [x] **2.3 三层无状态事件驱动协调循环** 实现单任务协调代理自动唤醒、`working_state` 原子更新、持久化收件箱合批消费、树状通信拓扑与跨任务只读产物引用
- [x] **2.4 按需工具装配与受限多 Worker 协作** 第二层协调代理按子作业挑选 Skill / MCP 并调度并行/接力 Worker，补充 `read_artifact_slice` 并升级 `lookup`
- [x] **2.5 防上下文爆炸后台滚动压缩** 接入游标阈值无感滚动压缩（`workbuddy/hy4flash`）与 7 天已终结任务冷沉淀
- [x] **2.6 二阶段轻量监测探针与自动止损** 实现规则哨兵 + `hy4flash` 按需语义复核 + 静默纠偏一次 + `Gate` 拦截与多通道即时汇报（独立边界模块，主干定稿后可按需并行）
- [x] **2.7 Worker 原生命令行接管闭环** 升级 `pivot_worker/terminal.py`、`host.py`、`takeover.py`，支持原生 Shell、独立低延迟 I/O 通道、「暂停接管 → 交还继续」回执与受控访问边界（独立边界模块，主干定稿后可按需并行）
- [x] **2.8 后端插件扩展点与 `docs/PLUGIN_DEV_GUIDE.md` 补全** 适配 `pivot.plugin/v1` 三层协调字段，统一执行器/探针/IM 注册入口并补全后端模板与校验命令

---

## 阶段三 全链路联调与独立验收准备

- [x] **3.1 `19127` 全流程混元 4 端到端闭环验证** 覆盖工具配置、连续发言、多卡分模型派发、纵向分支与装备徽标、探针拦截、一键终端接管与交还继续、Super Agent 全局 `lookup` 汇总与刷新持久化
- [x] **3.2 插件开发规范实操抽检** 验证按 `docs/PLUGIN_DEV_GUIDE.md` 新增或校验最小插件无需改动冻结内核
- [x] **3.3 明暗双模式 Playwright 全量复核与回归证据包整理**
- [ ] **3.4 另开独立验收会话完成最终验收**（通过前禁止宣称最终交付，禁止合入 `2888553`）

---

## 变更流水（按时间倒序追加）

### 2026-12-12 23:19 · 3.5.6
- 补齐全局派单入口，点击列内加号或已打开侧栏时点标题可定位。web11 336/336、类型和构建通过，选卡与派单两组各 6/6。
- 初次派单脚本同时命中容器与浮层，限定 aside 后实测通过。详细位置见 dispatch/result.log 和 overlay-final/result.log。

### 2026-12-12 23:15 · 3.5.6
- 四项原样通过。web10 为 336/336，full4 为 350 通过、7 项平台失败、3 跳过，Linux 11/11，HTTP 10/10。新 venv 安装与依赖检查通过。
- 19127 重启后 8 卡、4 插件。结构检查未通过，保留 HEAD 和当前差异。复验说明与本机索引已列，最终验收留给新会话。

### 2026-12-12 23:12 · 3.5.5f
- 亲看基线、代表页、历史会话和 visual3 两主题总览。复拍显式切到外观页，三尺寸 2x 共 66 张，页面横溢 0，各 93 请求，常规无错误。
- states2 的每主题 4 次受控断网均对应故障注入。混元真实 Linux 两卡分别保留再次拦截与完成，报告回读 SHA-256 一致。

### 2026-12-12 23:12 · 3.5.5e
- 右栏改覆盖，选卡按第二列位置平滑横移一次。overlay-final 明暗 3 尺寸共 6/6，宽度不变，手动滚动不回弹。
- 修告警语义、重复结果、流程文案、加载时误报断线和终端初连。首屏未请求 xterm、OrcaComposer、Daily。

### 2026-12-12 23:12 · 3.5.4
- 根目录成为正式源码，保留原 HUD 和 0003 迁移。首份源码归档在独立路径清单校验、4 插件、16 项专项、npm ci、类型与构建、空库启动通过。
- 额外 HTTP 基线先 4/10，再 9/10，补协调返工迭代和重新审批后 10/10（a2.log）。末轮包将再抽取复测。

### 2026-12-12 23:03 · 3.5.3
- long、full3 覆盖 100/1000 轮、合批迟回、压缩 CAS、双 Worker 部分失败及接力、限额熔断、多门禁、重启与重同步。
- linux5 新进程 PTY 旁路、暂停交还、断线重连和回收通过。浏览器刷新与历史恢复见 real/aux.log 和 final.log。

### 2026-12-12 23:03 · 3.5.2
- 全量 web9 类型、构建与 Vitest 336/336。full3 349 通过、7 失败、3 跳过，7 项均依赖 Linux /proc，linux5 在目标平台原样覆盖并通过 11/11。
- 保留 reproduction/causes.txt 原始失败归因和中间失败。独立 HTTP 套件另接临时服务，原始四项未改。

### 2026-12-12 22:58 · 3.5.5d
- AgentRow 与 AgentDetection 展示四种预设、官方入口、目标机器、授权和排错。控制面 PATH 和节点心跳仅作检测，不代表已通过执行验证。
- baseline/urls.txt 四项 HTTP 200，round2/ 完成明暗实拍。内置真实适配器为 Claude Code，其余需节点另装。

### 2026-12-12 22:58 · 3.5.5c
- 独立 daily 会话、附件、SSE 与终止，服务端拒绝任务副作用，按线程保留草稿和阅读位置。
- real/REPORT.md 记录混元真实问答、派单语句、附件、连发、停止、历史和刷新。初测时序与选错历史项保留在 e2e.log，aux、final 复核。工作派单单独新增 1 张卡。

### 2026-12-12 18:40 · 3.5.5b
- 保留 Pivot 品牌，采用错落三列与单气泡，缩小后仍可辨识。双气泡候选的重叠线在深色下不够清楚。
- workspace.css 与导航 SVG 统一尺寸、行距、内缩背景和焦点环，round1/icons-* 与 round2/contact-* 已亲看。1024 四列已显示，继续清理 12px 余量。

### 2026-12-12 18:20 · 3.5.1
- memory/views 按回合推进游标，commitments 增量合并并拦截漏项，wakes 统一剩余门禁，jobs 重校验装备；TaskFlow 限开放门禁。
- review-3.5/repro.log 原始 4 败，正式 tests/test_review34.py 与原件一致，edge.log 17/17。继续全量和异常注入。

### 2026-12-12 18:19 · 3.5.5a
- review-3.5/baseline 双主题 66 张实拍已看。浅色灰栏与白内容割裂，深色卡密且弱对比，告警近无色，聊天挤在派单栏，执行器行缺用途。
- 保留品牌，统一 20px 描边图标、4px 间距基数、14/13/12 层级与语义色。先复核三页，再推广。

### 2026-12-12 17:25 · 3.3 双主题回归与证据归档
- index.html、server-daemon、XtermHost 和适配器收尾。首屏脚本单次授权，去除远程字体依赖，改用本机字体。隔离内核与回归证据分别归档。
- 混元 60/60 内核专项、20/20 Web 专项、typecheck/build，前端全量 298/334，失败 36 与阶段一逐条一致。亲审明暗 28 图，106 请求无错误及测量溢出，见 p2/README.md。
- 等待另开 3.4 独立验收。只读节点分批启动，冷启动延迟需复核；未实测写权限、外部 MCP、IM 和局域网。保持隔离。

### 2026-12-12 17:20 · 3.2 最小插件抽检
- 从 PLUGIN_DEV_GUIDE 原样提取 brief-review 和 brief-check，放在 p2/plugin-example，未改冻结内核。
- 混元 pivot_app.plugin.cli validate 与 check.py 均退出 0，清单逐字节一致，重载摘要稳定，见 p2/32.log。
- 继续 3.3 桌面全页 2x 复核及证据包。

### 2026-12-12 17:19 · 3.1 真实双卡与接管
- jobs 仅推荐在线执行器，未启动的只读错配作业回退卡默认；skill_context 给受限 CLI 传短说明，Xterm 等实际回显，交还凭回执；按卡停止。
- 混元真实双卡与三份报告、探针拦截、UI 交还和 lookup 见 p2/{live3,summary,ui-verified,ledger-final,rolling,edge}.log、terminal-ui.png。专项 60/60，真实 flash 压缩 10→2 轮。
- 首轮网关报错、旧节点终端响应超时后重试成功。只读 Linux 验证，继续 3.2。

### 2026-12-12 17:03 · 2.8 后端插件与手册
- loader、registry、declarative、pivot_im、PLUGIN_DEV_GUIDE 增加兼容协调配置、可选静态适配器及校验模板；拆分合约、节点、事件投影和长测试。
- 混元 4 个工作流、33 项内核、typecheck/build 通过，p2/28.log。构建保留已有 CSS 和大块警告。
- 末次拆分待回归，IM 未配置外部目标。继续 3.1，仅更新本机预览。

### 2026-12-12 17:01 · 2.7 受控终端
- terminal_io/shell、host、takeover/handback、TakeoverPanel 等接入独立双向通道，默认关闭，显式启用后限制主人会话与节点。隔离安装 websockets。
- 混元 Linux 只读 Shell、类型检查见 p2/27.log，修复关闭竞态并升级认证夹具，pytest 25/25 见 p2/27d.log。
- 待 19127 真机暂停与交还。局域网需要受信任的 HTTPS 认证中间件。继续 2.8。

### 2026-12-12 16:55 · 2.6 规则与语义探针
- watchdog/probe/ProbeActions 对接受信事件，复核后再校验租约，静默重派限只读一次，升级为作业级 Gate 和 SSE。
- 混元 pytest test_scopes、npm run typecheck 均 0，p2/26.log，覆盖循环、越界、再漂移和 8 轮熔断。
- 真实 flash 复核及 IM 注册留后续，继续 2.7。

### 2026-12-12 16:54 · 2.5 后台滚动压缩
- memory/compression、main、views 按作用域合存摘要和游标，短事务比较旧游标，失败保留原文，复用原有七天过滤。
- 混元 pytest test_scopes 6/6，含 100 轮、迟到写入和预算上限，p2/25.log。
- 真实 flash 压缩留联调。继续 2.6 探针。

### 2026-12-12 16:53 · 2.4 装备与协作
- jobs、equipment、lookup、slice、TaskEquipment 和 TaskFlow 按作业装配，接力限 3 跳，控制端与执行机环境分列，仅回报允许键的存在性。
- 混元 pytest test_scopes 5/5、npm run typecheck 退出 0，p2/24.log。Worker 环境反馈追加后待复测。
- 在线节点只读，不为演示扩大 MCP 权限。继续 2.5。

### 2026-12-12 16:51 · 2.3 单卡协调与收件箱
- inbox/coordination/coordinator、turn_commit、OrcaChatHost 等按发送时冻结模型，独立唤醒复用消息租约，事务校验版本并合批，派单引用限定同会话。
- 混元 pytest tests/test_scopes.py 4/4、npm run typecheck 成功，p2/23.log。
- 目前仅默认装备，继续 2.4 配装、切片与并行。

### 2026-12-12 16:48 · 2.2 底座加固
- messages/guard/placement/wakes、pivot_loop、runner、sse、transport 和 AppShell 接通作用域锁、回执唤醒、配额与重同步。复用批量 fencing，取消跨卡级联。
- 混元 pytest test_scopes、test_ai_loop、test_dialog_thinking_kernel 共 11 项，p2/22.log。
- 熔断函数待 2.3 调度使用，后续注入并发与熔断。

### 2026-12-12 16:47 · 2.1 作用域与并行索引
- schema.py、0003_scopes.py 兼容 0001 动态建表，按用户回合回填消息，分离空作业门禁唯一约束，增加唤醒版本。
- 混元 pytest tests/test_scopes.py 临时 PG 升降级 1/1，证据 .artifacts/pivot-check/p2/{base,21}.log。
- 未迁移常驻 webtest。隔离内核被 Git 忽略，收尾另存源码包。继续 2.2。

### 2026-12-12 16:40 · 1.9 桌面预览与验证
- 19127 正在提供 16:35 构建 index-C6_ogwIO.js，首页与 12 个引用资源一致。证据归档 .artifacts/pivot-check/phase-one-20261212/，桌面 2x 见 desktop/，本地回环见 terminal/。
- 混元 typecheck、build、专项 115/115、清单 4/4 通过。全量 298/334，36 项与 HEAD 共同。全仓 shape 未过，改动文件无命中。明暗实拍 240 GET 无报错，已亲审流程、报告、窄桌面与 50 字符标尺。
- 等待用户体验确认，未独立验收。写操作和终端仅本地拦截验证，未真实派发或开启 Worker。确认后另开阶段二。

### 2026-12-12 16:36 · 1.9f 回归与页面取证
- 混元 /tmp/pivot2-last-build.log、-special.log、-tests.json、-audit.log 记录构建、115 项专项、全量对照与巡检，界面复核见 /tmp/pivot2-last/。
- 专项 115/115，全量 298/334，失败 36 项与 HEAD 共同、无新增。插件清单 4/4。全仓 shape 未过，35067 项均未指向变更文件。双主题报告无重复边框，1024 列宽 265px。
- 仅剩终端高分屏补丁的复测与证据收口，未接真实 Worker。

### 2026-12-12 16:34 · 1.7a 高分屏裁切
- XtermHost 对比物理像素和 CSS × DPR，尺寸不一致保留 DOM 渲染，兼容设备和正常高分屏仍尝试 WebGL。
- 混元 /tmp/pivot2-terminal/check.log 显示 2x WebGL 缓冲区 450×720 而非 900×1440，我在 light.png、dark.png 看见文字放大与右侧裁切。
- 复验高分屏回退、1x 加速与切页会话，仍限隔离回环。

### 2026-12-12 16:32 · 1.9e 桌面断点与终端尺寸修正
- workspace.css 修复 1024 桌面列宽和报告双框，summaryText 统一处理截断摘要，XtermHost/terminal.css 内嵌测量区避免 FitAddon 把留白计入终端高度。两项源文件定位断言随拆分迁移。
- 我已看 /tmp/pivot2-final/ 明暗报告、分支汇合与 /tmp/pivot2-terminal/ 明暗本地 ANSI 测试图。WebGL 使用 canvas，不能沿用 DOM 行数判断内容。
- 继续构建复验所改视图与对照全量。

### 2026-12-12 16:28 · 1.9d 连发和能力写入取证
- 混元在独立 Chrome 上下文验证用户交互，写请求全部本地拦截。无源码和账本写入。
- /tmp/pivot2-interactions.log 记录 8 次消息提交含 1 次同 ID 重试，跨两卡和全局隔离，偏好切换清除、5 次能力写入、明文拒绝。v3 专项 115/115。
- 已更新 19127 dist，补跑最新构建交互和明暗复核。

### 2026-12-12 16:27 · 1.9c 规矩巡检整改
- 拆出 useBoardColumns.ts 与 contracts/execution.ts，workspace.css 清理未使用规则，任务状态统一用语义色，TaskFlow 调整计时启动。
- 混元 /tmp/pivot2-audit.log 中 4 份插件清单通过，禁词/保护目录无命中。check_shape 在变更文件报告的 8 项已逐一处理，待复跑。
- 继续复验 19127 桌面、渲染和专项。

### 2026-12-12 16:26 · 1.9b 第二轮实机复核
- TaskPanel/TaskFlow 保留切页时展开与筛选，隐藏时停表。OrcaChatHost、OrcaRows、OrcaWorkerSheet 拆掉循环依赖，修复详情重拉。调整明暗截图中的摘要标题并迁移四列与模型契约测试。
- 混元第二轮 typecheck/build 通过，/tmp/pivot2-v2/ 明暗 16 图、132 请求无异常。我已复核任务、流程、工具、终端入口；选中卡在面板左侧。专项 66/67 的旧三列断言已修。
- 继续复跑并取证离线交互和终端渲染。全仓 check_shape 仍报错，排查本次增量。

### 2026-12-12 16:21 · 1.9a 阶段一专项用例
- phase-one.test.ts 新增分支并发、作用域、连发、插件、敏感配置用例。迁移终端、设置注册与列位置的既有断言，保留旁路回收和门禁检查。
- 纯净 HEAD 混元复测 270/322，基线 /tmp/pivot2-head.json。新版构建和新增测试待混元回传。
- 继续核对全量差异和明暗截图。

### 2026-12-12 16:19 · 1.7 懒加载终端
- TakeoverPanel、XtermHost、terminal.css、contracts/api.ts、package 文件采用 Orca 双主题、按需 WebGL 和 DOM 回退。显式连接旁路，限次重连，关卡清理迟到会话。
- 现有 react-i18next peer 冲突，新增 WebGL 用 legacy-peer-deps。待构建与终端截图。
- 继续 1.9 验证。无真实 workspace_path 时隐藏复制，暂停交还与 Shell 留阶段二。

### 2026-12-12 16:18 · 1.8 前端开发手册
- docs/PLUGIN_DEV_GUIDE.md 说明冻结范围、设置与屏幕及产物模板、样例目录、能力接口边界和混元验证命令。
- 对照 registry/plugins.ts 与实际宿主路径编写，示例与契约验证待阶段一专项。
- 继续 1.7 终端。后端模板待阶段二。

### 2026-12-12 16:18 · 1.2a 首轮看图修正
- MissionControlStage 用 ResizeObserver 保持所选列可见。TaskBrief 去掉会建关联卡的 followup 动作。OrcaChatHost、OrcaChatTranscript 将终态节点思考集中折叠。
- 混元初版 typecheck、build、33 项通过，/tmp/pivot2-review/{light,dark}-{board,chat,flow,global}.png 无页面横溢。个人看图发现所选列被遮、终态记录松散，已修改待复拍。
- 继续插件手册、终端与复拍。

### 2026-12-12 16:17 · 1.6 工具与技能
- plugins/capabilities、contracts/capabilities.ts、transport.ts 接通列表、内置安装、完整替换、开关和删除，支持标准单服务 JSON 与表单，键值非空拒绝导入。
- 已逐项对照 capabilities.py。仅相同摘要的内置技能回填原文，无法回读的定义明确提示替换。待混元测试截图。
- 继续 1.8 前端手册和 1.7 终端。宿主机环境变量是否就绪尚无探测接口。

### 2026-12-12 16:15 · 1.6a 前端注册入口
- registry/plugins.ts 统一设置、屏幕与产物，原入口兼容导出。SettingsModal 按声明分组搜索，TaskBrief 直接消费注册渲染器，新增纯文本插件。
- 旧版仅声明渲染器，任务预览绕过注册表，现已打通。待工具页就位后一起验证。
- 继续 1.6 能力页与契约。

### 2026-12-12 16:14 · 1.5 非阻塞发言
- OrcaComposer、chatDrafts、useChatOutbox、store 与消息投影按作用域排队，回执和 SSE 去重，失败沿用原 ID 重试，停止只随当前回合显示。拆分原 1200 行对话视图及 800 行适配器，修复 appearance 无 window 读取。
- 混元初测 52 项失败，已委托独立 HEAD 对照；新交互待验证。
- 继续 1.6 插件与工具。内核仍按 session 串行消费。

### 2026-12-12 16:13 · 1.4 任务模型胶囊
- WorkerModel、OrcaChatHost、MissionControlStage、OrcaChatTranscript、taskPanel.css 接入 model.worker 的保存与清除。仅列已验证的混元 4，保存中防止旧偏好误派。
- 已核对 turns.py 的 WORKER_MODEL_PREF_KEY 与 preferences PUT，待运行取证。
- 偏好对后续派发持续生效，逐卡冻结留阶段二。继续 1.5 连发。

### 2026-12-12 16:12 · 1.3 纵向流程线
- TaskFlow、taskFlowModel、taskFlow.css、TaskPanel、contracts/api.ts 与 workspace-flow 测试改为逐行 SVG，按真实租约分轨汇合，支持高亮、筛选、展开、终端和产物。
- 已核对隔离内核 EventView，装备、探针、参数、作业 ID 仅有值时展示。待单测与截图。
- 继续 1.4 偏好胶囊。装备透传和单卡覆盖写入待阶段二接口。

### 2026-12-12 16:11 · 1.2 单任务标签
- TaskPanel、OrcaChatHost、TaskBrief、TaskFlow、orcaChatAdapter 与工作台移除跨卡引用和旧悬浮入口。按任务重置标签，切页保留输入和审批，只对 ready 节点显示终端。
- 已调整 workspace-flow 测试入参，待混元构建取证。
- 继续 1.3 真实事件轨道，终端外壳在 1.7 打磨。

### 2026-12-12 16:10 · 1.1 四列看板
- MissionControlStage.tsx、workspace.css 恢复四列，沿用列顺序和空态，去掉失效的单列网格与整板空态，保留横滚和减弱动效。
- 混元取证基线 HEAD 54502e17，19127 HTTP 200 直读 frontend/dist。新版待构建抓图。
- 继续 1.2 单卡隔离与标签，复核窄屏横滚。

### 2026-12-12 规划定稿、精简规矩与实时进度账本初始化
- **完成内容** 完成三层自主编排、多列看板、纵向分支流程线、Skill 与工具设置页、二阶段监测探针、Worker 命令行接管与轻量化终端、开放插件体系、极简低 Token 防腐化规矩及 6.3 Astra 加免费混元 4 协同方案沉淀。
- **本地基线提交** 前置已验证的桌面 Web 设置页、快捷派活与矢量图标等改动已本地提交为 `c2dbfed0`（`npm run typecheck` 与 `tests/workspace-flow.test.ts` 8/8 通过），未合并未推送。
- **源码核查补漏** 逐文件审计 `.artifacts/pivot-check/kernel` 后，将 6 项三层内核关键加固项（作用域并发锁、`pivot_loop` 思考透传、`Job`/`Task` 终态解耦与持久化唤醒、`gates` 并行索引与整卡取消、协调代理唤醒轮次熔断、SSE 断线重同步与 WebSocket CSP）写入计划书第 4.4 节与阶段二 `2.2`。
- **产出文档** `AGENTS.md`（常驻精简规矩，控制在 30 行内）、`docs/three-layer-orchestration-plan.md`（12 节完整计划书）、`docs/handoff-prompt-6.3-astra.md`（分段接手提示词）、`docs/DEV_PROGRESS.md`（本实时进度账本）。
- **关键决策** 采用「三段接力 + 主干单控 + 独立边界按需并行」推进，日常规矩用极短 `AGENTS.md` 配合免费混元 4 自动巡检落地，核心目标与第 12 节红线强锁，其余推荐基线授权 **6.3 Astra** 自由优化。
- **未决项与下一步** 阶段一至阶段三代码均未动工，下一步由阶段一 **6.3 Astra** 从 `1.1` 启动编码并逐项实时回写本账本。

### 2026-12-19 · 第二轮视觉重构收口审计
- 合并后完整回归通过：`npm run typecheck`、`npm test -- --run`（76 个文件、741 项）、`npm run build`、`git diff --check`。
- 生产构建由隔离只读 fixture 提供预览，实拍并保存 1280×720、1440×900、1920×1080、375×812、390×844、430×932，以及浅色、深色和材质 A/B/C 截图。六个视口的 scrollWidth 与 innerWidth 一致。
- 任务详情抽屉已在真实浏览器中打开并确认标题、状态和流程线入口。fixture 的任务详情事件为空，主体没有产生可见时间线，因此 TaskProgressStrip 的等待、断线、失败和执行状态由 `frontend/tests/task-progress.test.ts` 及真实工作台流程线接入验证。
- 问题表与证据索引见 `docs/visual-audit-second-round.md`。本轮未修改后端 API、权限、认证、数据结构或发布脚本，也未推送、打标签或发布。
- 尚未覆盖真实后端 SSE、真实执行器、axe-core、实体触控设备、系统键盘弹出、网络异常注入，以及引导、安全访问、首次任务、设置、插件、定时任务、反馈、更新和 Magpie 的本轮重新逐页取证。

### 2026-12-19 · 状态语义、长列表与首屏资源第二轮收口
- 逻辑组统一任务进度状态，区分排队、待领取、执行、审批/澄清/验收、依赖、暂停、完成、失败、断线和历史作业。移除进度摘要整条 `aria-live`，仅保留当前租约的实时标记，完成任务不再伪装执行中。
- 长任务入口改为分段/渐进加载，活动流、对话记录、Daily、流程线和时间线首屏分别限制在 32 条左右，支持继续加载、跳到最新和保持滚动锚点。隔离 Chromium 证据确认 1000 条数据下首屏 32 行且无横向溢出。
- 原生聊天样式拆分为 critical 与按需 CSS。生产入口 CSS gzip 从约 233.9 KiB 降至 108.8 KiB，未知 Tailwind at-rule 警告从 22 条降至 0。构建增加入口预算检查。
- 验证通过 `npm run typecheck`、`npm test -- --run`（81 个文件、771 项）、`npm run build`、`git diff --check`。
- CVM 已预置 `/etc/systemd/system/pivot2-v1-updater.service.d/10-host-github-env.conf`，仅为专用只读 GitHub Token 提供安全入口，主服务未重启。专用凭据仍需用户在本机隐藏输入后才会安装，未把本机高权限登录复制到服务器。
- [x] RC5 修复了无能力上下文仍显示机器操作入口、优先级菜单 Esc 冒泡和任务抽屉覆盖页头按钮的问题。RC5 全部工程门禁通过，五视口独立验收标准动作无失败，12 种几何尺寸和 105 个 axe 页面扫描完成。
- [ ] 正式发布仍阻塞。现网 404/403、无新版调度声明和未测写类、过期、升级、非 Chromium 流程均未被伪造为通过。
