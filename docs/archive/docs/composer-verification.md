# Agent Composer 隔离验收记录

日期：2026-12-03。范围仅为 `/data/workspace/TencentProject/pivot2`；ADR-0002 保持 Proposed。未 commit、push、部署、切流或改旧仓/旧服务。

## 已实现与已隔离实测

- 2026-12-04 视觉修正：按 `anomalyco/opencode@8c49c370431e5173cbf187862f473fdedaf2aaf1` 官方 `editor.tsx/css`，适配 12px 圆角、44px 工具栏、13px/20px 文字区、横向附件卡与方形发送按钮；沿用 Pivot2 tokens，不引入 SolidJS/OpenCode 运行时。最新六张同状态截图和 IME/菜单/触屏/失败草稿交互均重新 PASS。
- 一条消息一个持久回合，固定规范化文本/目标/有序 handle 与 `client_message_id`；唯一约束处理首次并发，同 ID 异内容 409。前端明确 4xx 不重发，网络/5xx 先快照对账，仅终态可确认收件，之后以原 ID 重试。
- 数据库行锁认领单个 turn，owner/attempt/lease 提交校验，长调用续租，过期恢复递增 attempt。两 Runner 同时争一个 pending turn 只有一个模型调用、一个任务、一个 Job、一份回复。
- 停止事务按会话与 turn 持久落 stop/aborted，随后取消对应 Runner task；迟到结果不能覆盖终态或派单，下一回合独立。按钮回执与 SSE 按 turn 更新 Composer，任务卡取消仍只取消任务。
- 文本/PNG 真实内容进入隔离主脑；随机 handle、私有原子文件、digest、生命周期和 Job/租约/fencing/源消息授权。无附件能力的执行器不能领单；Worker 物化 Job 隔离只读文件。账本/SSE 无 base64、字节或私有宿主路径。
- 目标查询不自动重跑；明确续作核对原任务会话/状态/插件，并保留原 access/门禁。跨会话任务、门禁、附件、产物、SSE 与投影读取已封闭。
- `scripts/done.sh` 使用显式模拟主脑、随机回环端口、独立 PG/私有附件/产物目录；不接受非回环 BASE_URL。未启动真实 Worker。

## 证据

1. `XDG_RUNTIME_DIR="$PWD/.runtime-tests" bash scripts/done.sh`：`.artifacts/composer/done-latest.log` 为 `DONE 8/8`；unit、shape、budget、accept 10/10、layer、touch 6、frontend、writes 全 PASS。
2. `frontend`：typecheck、Vitest 4/4、Vite build 通过；重试仅对不确定故障，409 不重发，旧 turn end 不清新 turn。
3. `tests/test_composer.py`：15/15；包含同 ID 冲突、A/B 目标与真实附件隔离、两 Runner 竞争、pending/过期恢复、慢流停止/下一回合、图片实际内容、续作原权限、跨会话与 Worker 授权。
4. `python .artifacts/composer/capture.py`（机器现有 Playwright 环境）：`browser-verification.json=PASS`；1440/768/390 × 浅/深六张截图，IME、菜单 Esc/焦点、独立草稿、失败保留后续输入、贴图/拖拽、触屏 Enter 与 44px。
5. `.artifacts/composer/live_verify.py`：真实构建前端 + Chromium + FastAPI/SSE + 独立 PG，显式模拟主脑。`live-browser-verification.json=PASS`：真实派单、停止不迟到派单、下一回合完成、PNG 实际读取；4 条用户消息/3 条回复，迟到派单 0，私有泄漏 0。
6. `.artifacts/composer/shape-final.json`：视觉修正后核心 4148（含并行 Magpie）；九表、四折叠字段、六类 SSE。Composer 死样式/网络越界已清零；当前合并树仍有并行 `tests/test_model_settings.py`、`tests/test_integrated_install.py` 的 `monkeypatch` G6b 两项，故最新全量 **不能记为 DONE 8/8**。

## 未完成/待许可

- 真实 Magpie 模型调用、真实供应商额度、真实 Worker/进程执行：未调用，**待实测**，隔离 FakeExecutor/模拟主脑不计真实通过。
- 生产部署、Nginx/8421 切流、旧库迁移、SSO/PITR：未执行。
- 既有 Magpie M1 服务端会话撤销缺口仍 BLOCKED，见 `docs/model-settings-verification.md`。
- 本记录覆盖工作树内并行 Magpie/总控台改动，不将行数或全部结果归功于单一 ADR。

回退：仅撤 Pivot2 Composer/附件适配、用户/Worker 路由和持久回合改动；保留 ADR-0001/Magpie，不删除已绑定用户资料，不操作旧库/旧服务。
