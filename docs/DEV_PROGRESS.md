# Pivot2 升级开发实时进度账本

> **维护纪律（强制执行）**
> 进场先读本文件，每完成一个子模块立即回写状态勾选与精简流水，严禁攒到阶段末补记。完整设计见 `docs/three-layer-orchestration-plan.md`，常驻规矩见仓库根目录 `AGENTS.md`。

## 当前环境与基线快照

- **最后更新时间** `2026-12-12`
- **工作仓库与分支** `/Users/franklynxu/pivot2-codex/pivot-agent-console`，分支 `feat/dialog-orca-thinking-frontend-rework-83b93136`（前置前端成果已本地提交至 `c2dbfed0`，工作区干净，未合并、未推送、未部署）
- **本地常驻预览** `http://127.0.0.1:19127/pivot2/`（守护脚本 `.artifacts/pivot-check/server-daemon.py`，隔离内核 `.artifacts/pivot-check/kernel`，本地 Magpie `127.0.0.1:3425` 仅放行 `workbuddy/hy4std` 与 `workbuddy/hy4flash`，Linux 节点 `pivot2-hy4-local`）
- **当前所处阶段** `方案与开发规矩已定稿，待启动阶段一（桌面 Web 核心体验与界面重构）`
- **下一位代理首选动作** 按 `docs/handoff-prompt-6.3-astra.md` 的阶段一提示词切入，先完成 `1.1` 多列看板恢复与 `1.2` 单任务三标签切换。

---

## 已就绪前置基础（上一轮已验证并运行于 `19127`）

- [x] 修复 macOS APFS 大小写冲突（`taskFlow.ts` 迁移至 `taskFlowModel.ts`）
- [x] 全工作区铺满式 Orca 风格设置页、执行器原位展开配置与节点在线标签
- [x] 左侧栏底部快捷派活输入框
- [x] 明暗双主题高清矢量品牌图标与 favicon（`frontend/public/images/pivot-icon.svg`、`MulticaChrome.tsx`）
- [x] `TaskBrief`、`OrcaChatHost`、`OrcaChatTranscript` 摘要截断、行内代码换行与空白思考行打磨（`typecheck`、`workspace-flow.test.ts` 8/8、Playwright 明暗 2x 截图与混元 4 实机追问已通过）

---

## 阶段一 桌面 Web 核心体验与界面重构（主控 6.3 Astra）

- [ ] **1.1 恢复 Multica 多列纵向看板** 移除 `MissionControlStage.tsx` 空列过滤与 `workspace.css` 宽网格覆盖，四列常驻并排纵向堆叠
- [ ] **1.2 单任务面板顶部「对话 / 流程线 / 终端」标签 + 严格单任务隔离** 移除跨任务「上游 / 后续」串联跳转
- [ ] **1.3 Agent HUD 风格纵向分支流程线** 重写 `TaskFlow.tsx` / `taskFlowModel.ts`，实现左侧主干 + 彩色平滑贝塞尔分支、节点图标、耗时胶囊、挂载 Skill/MCP 徽标、探针拦截高亮、节点终端入口、筛选栏与展开明细
- [ ] **1.4 Super Agent 输入框任务模型胶囊** 接入轻量模型选择器，先接通 `preference/model.worker`
- [ ] **1.5 Group Bot 非阻塞连续发言体验** 解除 `OrcaComposer` 在 `working` 态下的输入锁定，分离发送与停止键，支持连发乐观入队
- [ ] **1.6 前端插件注册表收口 + 设置页「工具与技能」插件化接入** 收口 `frontend/src/registry/plugins.ts`，迁移 Orca `BotSkillsSection` / `BotToolsSection` 样式并接通 `/api/v1/user/capabilities`
- [ ] **1.7 轻量化高质感终端视图** 重构 `XtermHost.tsx` 并收拢进单任务 `终端` 标签，支持按需懒加载、WebGL 加速、Orca 明暗主题色板与仿 CMUX 极简顶栏
- [ ] **1.8 沉淀前端插件规范** 创建面向 AI 阅读的 `docs/PLUGIN_DEV_GUIDE.md`（先完成内核冻结区清单与前端插件最小模板及校验命令）
- [ ] **1.9 阶段一验证与 `19127` 实机交付** 免费混元 4 跑完 `typecheck` / 单测 / 构建 / 规矩巡检 / Playwright 明暗 2x 截图，6.3 Astra 看图打磨通过后交用户体验

---

## 阶段二 内核三层底座、防爆上下文、探针与终端升级（新会话 6.3 Astra）

- [ ] **2.1 Alembic 数据表迁移** 演进 `tasks`、`jobs`、`messages`、`gates`、`events` 字段与新索引（含并行 Worker 下的 `jobs` 与 `gates` 唯一索引细化）
- [ ] **2.2 内核 6 项关键底座加固** 按 `(session_id, task_id)` 下沉串行锁、打通 `pivot_loop` 并透传思考事件、解耦 `Job` 与 `Task` 终态并持久化唤醒标记、停用旧跨任务级联取消、补齐整卡批量取消与协调代理最大唤醒轮次熔断、补充 SSE `epoch` / `resync_required` 与 WebSocket CSP 放行
- [ ] **2.3 三层无状态事件驱动协调循环** 实现单任务协调代理自动唤醒、`working_state` 原子更新、持久化收件箱合批消费、树状通信拓扑与跨任务只读产物引用
- [ ] **2.4 按需工具装配与受限多 Worker 协作** 第二层协调代理按子作业挑选 Skill / MCP 并调度并行/接力 Worker，补充 `read_artifact_slice` 并升级 `lookup`
- [ ] **2.5 防上下文爆炸后台滚动压缩** 接入游标阈值无感滚动压缩（`workbuddy/hy4flash`）与 7 天已终结任务冷沉淀
- [ ] **2.6 二阶段轻量监测探针与自动止损** 实现规则哨兵 + `hy4flash` 按需语义复核 + 静默纠偏一次 + `Gate` 拦截与多通道即时汇报（独立边界模块，主干定稿后可按需并行）
- [ ] **2.7 Worker 原生命令行接管闭环** 升级 `pivot_worker/terminal.py`、`host.py`、`takeover.py`，支持原生 Shell、独立低延迟 I/O 通道、「暂停接管 → 交还继续」回执与受控访问边界（独立边界模块，主干定稿后可按需并行）
- [ ] **2.8 后端插件扩展点与 `docs/PLUGIN_DEV_GUIDE.md` 补全** 适配 `pivot.plugin/v1` 三层协调字段，统一执行器/探针/IM 注册入口并补全后端模板与校验命令

---

## 阶段三 全链路联调与独立验收准备

- [ ] **3.1 `19127` 全流程混元 4 端到端闭环验证** 覆盖工具配置、连续发言、多卡分模型派发、纵向分支与装备徽标、探针拦截、一键终端接管与交还继续、Super Agent 全局 `lookup` 汇总与刷新持久化
- [ ] **3.2 插件开发规范实操抽检** 验证按 `docs/PLUGIN_DEV_GUIDE.md` 新增或校验最小插件无需改动冻结内核
- [ ] **3.3 明暗双模式 Playwright 全量复核与回归证据包整理**
- [ ] **3.4 另开独立验收会话完成最终验收**（通过前禁止宣称最终交付，禁止合入 `2888553`）

---

## 变更流水（按时间倒序追加）

### 2026-12-12 规划定稿、精简规矩与实时进度账本初始化
- **完成内容** 完成三层自主编排、多列看板、纵向分支流程线、Skill 与工具设置页、二阶段监测探针、Worker 命令行接管与轻量化终端、开放插件体系、极简低 Token 防腐化规矩及 6.3 Astra 加免费混元 4 协同方案沉淀。
- **本地基线提交** 前置已验证的桌面 Web 设置页、快捷派活与矢量图标等改动已本地提交为 `c2dbfed0`（`npm run typecheck` 与 `tests/workspace-flow.test.ts` 8/8 通过），未合并未推送。
- **源码核查补漏** 逐文件审计 `.artifacts/pivot-check/kernel` 后，将 6 项三层内核关键加固项（作用域并发锁、`pivot_loop` 思考透传、`Job`/`Task` 终态解耦与持久化唤醒、`gates` 并行索引与整卡取消、协调代理唤醒轮次熔断、SSE 断线重同步与 WebSocket CSP）写入计划书第 4.4 节与阶段二 `2.2`。
- **产出文档** `AGENTS.md`（常驻精简规矩，控制在 30 行内）、`docs/three-layer-orchestration-plan.md`（12 节完整计划书）、`docs/handoff-prompt-6.3-astra.md`（分段接手提示词）、`docs/DEV_PROGRESS.md`（本实时进度账本）。
- **关键决策** 采用「三段接力 + 主干单控 + 独立边界按需并行」推进，日常规矩用极短 `AGENTS.md` 配合免费混元 4 自动巡检落地，核心目标与第 12 节红线强锁，其余推荐基线授权 **6.3 Astra** 自由优化。
- **未决项与下一步** 阶段一至阶段三代码均未动工，下一步由阶段一 **6.3 Astra** 从 `1.1` 启动编码并逐项实时回写本账本。
