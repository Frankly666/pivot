# Pivot2 · 协作规则

1. **只读参考约束**：`/data/workspace/TencentProject/pivot` 是只读参考，严禁修改或从它 import。
2. **红线门禁**：每次修改后必须通过 `bash scripts/done.sh`（8/8）。
3. **单向依赖白名单**：`pivot_ai` / `pivot_loop` / `pivot_ledger` 零互赖；只有 `pivot_ledger/` 可写 `tasks` 与 `events`；能力只能通过 `plugins/<name>/plugin.yaml` + `skills/` 声明，禁止写入内核代码。
4. **前端零耦合**：只认 `/api/v1/user/*` + 6 种 SSE + `src/contracts/api.ts`；只允许 `src/lib/transport.ts` 发起网络请求；`AppShell` 与 `SettingsModal` 只读 `src/registry/*`；色值只允许在 `src/styles/tokens.css`。
5. **概念与体量上限**：核心包 ≤ 8,000 行、9 张表、4 个任务折叠字段；新增概念须先写 ADR（含新增/删除概念与净行数变化）。
6. **并行协作规则**

   - **一卡一 worktree 一分支**：`scripts/wt.sh new <卡号>` → `../pivot2-wt/<卡号>`，分支 `wip/<卡号>`。门禁、日志、commit 都在自己树里。收尾 = 本分支 commit + `docs/<卡号>-verification.md`，不合并不推送。
   - **泳道独占**：

     | 泳道 | 独占目录 |
     | --- | --- |
     | 内核 | `pivot_ledger/` `pivot_loop/` `pivot_ai/` `pivot_app/` `migrations/` `agent/` `plugins/` |
     | Worker | `pivot_worker/` |
     | 前端 | `frontend/` |
     | 部署 | `deploy/` `install.sh` |

   - **集成者专属（任何卡禁碰）**：`scripts/*`、`Agent.md`、`AGENT_CONTEXT.md`、`docs/ROADMAP.md`、`docs/BOARD.md`、`pyproject.toml`、`scripts/shape_budget.json`。
   - **测试只新增** `tests/test_<卡号>_*.py`，不改已有测试文件。跨泳道的需求先出契约卡，再拆并行卡。
   - **白名单外需求**写入本卡验收文档的「需决策」小节并停下，不自扩范围。
   - **合并由用户授权、串行进行**；合并树重跑 `DONE 8/8` 后，由集成者更新 `docs/BOARD.md` 与 `AGENT_CONTEXT.md`。

