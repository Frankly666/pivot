# Pivot2 · 协作规则

1. **只读参考约束**：`/data/workspace/TencentProject/pivot` 是只读参考，严禁修改或从它 import。
2. **红线门禁**：每次修改后必须通过 `bash scripts/done.sh`（8/8）。
3. **单向依赖白名单**：`pivot_ai` / `pivot_loop` / `pivot_ledger` 零互赖；只有 `pivot_ledger/` 可写 `tasks` 与 `events`；能力只能通过 `plugins/<name>/plugin.yaml` + `skills/` 声明，禁止写入内核代码。
4. **前端零耦合**：只认 `/api/v1/user/*` + 6 种 SSE + `src/contracts/api.ts`；只允许 `src/lib/transport.ts` 发起网络请求；`AppShell` 与 `SettingsModal` 只读 `src/registry/*`；色值只允许在 `src/styles/tokens.css`。
5. **概念与体量上限**：核心包 ≤ 8,000 行、9 张表、4 个任务折叠字段；新增概念须先写 ADR（含新增/删除概念与净行数变化）。
