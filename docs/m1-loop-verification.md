# M1-A · 本机第一次真闭环 · 验证文档（分阶段落盘，断线据此续跑）

- 卡号：`m1-loop`，分支 `wip/m1-loop`，工作树 `/data/workspace/TencentProject/pivot2-wt/m1-loop`
- 起始 commit：`b0856bf`（M0 收口）
- 门禁基线：`.artifacts/m1/baseline-done.log` → `DONE 8/8`
- 隔离栈：`scripts/dev_server.py --pgdata <树>/.artifacts/pgdata_m1 --port 58549`（未触碰 8421 / nginx / 旧仓 / 生产 Magpie）

## P1 隔离栈 + 真模型回答

| 项 | 结论 | 证据 |
| --- | --- | --- |
| 隔离栈启动 | 通过。`GET /api/health` → `{"ok":true,"contract":"pivot2","plugins":4}` | `.artifacts/m1/p1/health.json`、`.artifacts/m1/server.log` |
| 用户 API 发「你好」 | 通过。`POST /api/v1/user/messages` → 真模型回答「你好，我是 Pivot。需要我帮你改代码、调研问题，还是处理其他任务？」 | `.artifacts/m1/p1/messages-hello.json` |
| 主脑模型 | `cursor/grok-4.7@500k`（`PIVOT_ROUTER_MODEL`），经本机 Magpie `127.0.0.1:3425`，`/v1/messages` 实测 200 | `.artifacts/m1/p1/settings.json`、`/tmp/m1-probe.json`（一次性 curl，未入库） |
| 只加载 research 插件 | **未做到（配置层）**，改由 Worker 侧拒收非 readonly（见「自主决策」） | `.artifacts/m1/p1/plugins.json`（仍为 4 个插件） |

### 自主决策

1. **插件收窄走 Worker 侧，而非改 `scripts/dev_server.py`。** 目标要求「优先 `PIVOT_PLUGIN_PATHS` 等配置，做不到则 Worker 侧拒收非 readonly」。
   实测：`pivot_app/settings.py` 已支持 `PIVOT_PLUGIN_PATHS`，但 `scripts/dev_server.py:44` 用
   `AppSettings.from_env(root_dir=ROOT, ...)` 把 `root_dir` 写死为仓库根，`main.py:26` 的
   `search_dirs = [cfg.root_dir / "plugins", *cfg.plugin_paths]` 因此永远先扫到仓库自带 4 个插件；
   设置 `PIVOT_ROOT_DIR` 也无效（`from_env` 的显式参数优先）。`scripts/*` 属白名单外（可运行不可改），
   故按目标给出的备选路径在 Worker 侧拒收非 readonly。
2. **`PIVOT_MAGPIE_TOKEN` 取 `pivot-local-loopback`。** 本机 Magpie 3425 对 `/v1/models` 与 `/v1/messages`
   无鉴权也返回 200，带任意 Bearer 同样 200；未读取、未落盘任何真实令牌。

## P2 执行器真机探针（`ClaudeCodeExecutor`）

探针方法：在与 `host._spawn` 相同的环境下（`strip_control_plane_secrets` + 独立 `CLAUDE_CONFIG_DIR` + `cwd=scratch`）
直跑 `ClaudeCodeExecutor.build_cmd` 生成的命令，原始 stream-json 录在 `.artifacts/m1/p2/`。
探针脚本 `.artifacts/m1/p2/probe_stream.py`（一次性脚本，未入库）。

| # | 探针项 | 实测结论 | 证据 |
| --- | --- | --- | --- |
| ① | 插件 `model: sonnet` 经 Magpie 能否解析 | **不能可靠解析**。`--model sonnet` 是别名，经继承的 `ANTHROPIC_DEFAULT_SONNET_MODEL` 落到 `cursor/claude-fable-5-2@1m`；该模型在网关被封（`502 Cursor: Model Blocked`），CLI 进入 9 次 `api_retry` 后挂住，120s 超时被杀，无 `result`。 | `.artifacts/m1/p2/stream-raw.jsonl`（`system/init.model` + `system/api_retry`） |
| ② | `claude -p` 无权限参数时 Read/Grep/Glob 是否被拒 | **Read 放行；Grep/Glob 缺失；写工具被拒但靠提示词不可靠**。无参数时 `permissionMode=default`：Read 成功；Grep/Glob 因继承 `ENABLE_TOOL_SEARCH=true` 变成延迟工具，模型 `ToolSearch` 找不到，改用 Bash；`Bash`（含 `echo` 的复合命令）、`Write` 被拒（`permission_denials` 有记录）。显式 `--tools Read,Grep,Glob --allowedTools … --disallowedTools Write,Edit,NotebookEdit,Bash,WebFetch,WebSearch --permission-prompts none` 后：Grep/Glob 正常返回，Write/Bash 不在工具集内，scratch 目录零新增文件。 | `.artifacts/m1/p2/stream-perm.jsonl`、`stream-grep.jsonl`、`stream-write.jsonl`、`stream-allow.jsonl` |
| ③ | 新 `CLAUDE_CONFIG_DIR` 下鉴权来源 | **来自继承的环境变量**（`ANTHROPIC_AUTH_TOKEN` + `ANTHROPIC_BASE_URL`，指向 Magpie），`system/init.apiKeySource=none`，新配置目录下无 `.credentials.json`；去掉这两个变量即 `Not logged in · Please run /login`。`--setting-sources` 与否不影响鉴权。 | `.artifacts/m1/p2/stream-final.jsonl`、`.artifacts/m1/p2/stderr-final.log` |
| ④ | stream-json 的 `result` 能否被 `parse` 与 `_receipt_problem` 判为可结案 | **能**。`{"type":"result","subtype":"success","is_error":false,"result":"项目代号是**蓝鲸**，截止日期为 **2026-12-31**。"}`，`parse` 产出 `completed`；`_receipt_problem` 三个条件（占位结论 / 无动作无核查 / 产物未登记）均不触发。 | `.artifacts/m1/p2/stream-final.jsonl` |

### 探针过程中的其他事实

- Worker 候选模型经 Magpie `/v1/messages`（带 `tools`）实测 200 且返回 `tool_use`：`workbuddy/kimi-k3.1-pro`、`workbuddy/minimax-m4`、`workbuddy/deepseek-v4.1-flash`。
- `workbuddy/minimax-m4`、`cursor/claude-sonnet-5-5`、`workbuddy/claude-sonnet-5-5` 纯文本 200。
- `--fallback-model workbuddy/minimax-m4` 对被封模型有效：`system/model_fallback` 后 `result.is_error=false`，`modelUsage` 为 fallback 模型。
- 附件目录在只读工具集下可直接 `Read`（绝对路径），无需 `--add-dir`；为最小改动不加。
- 真实回执 `result` 含 `usage`（`input_tokens`/`output_tokens`/`cache_read_input_tokens`）与 `modelUsage`（按模型）、`total_cost_usd`、`num_turns`，可满足 DoD 的 token 记录。
- 夹具敏感串扫描：`stream-final.jsonl` / `stream-raw.jsonl` 仅命中 `served_by_anthropic` 字段名，无令牌。

### 自主决策

3. **Worker 默认模型取 `workbuddy/kimi-k3.1-pro`（目标指定的首选），备选 `workbuddy/minimax-m4`**（目标指定的次选）。
   `--model` 一律传完整网关 ID：完整 ID 原样透传；裸别名（`sonnet` 等）只在显式映射时使用，否则替换为默认 ID 并配 `--fallback-model`。
4. **readonly Job 强制工具白名单**（`Read,Grep,Glob`）+ 写/外网工具黑名单 + `--permission-prompts none`。
   依据是探针 ②：无参数时「能写」只靠模型自觉与默认权限位，不构成边界。
5. **不改 `ANTHROPIC_*` / `CLAUDE_CODE_*` 继承策略**（目标硬禁区）。探针 ③ 的鉴权依赖继承，已如实记录为遗留风险，不在本卡处理。

### 遗留

- L1：插件收窄只能靠 Worker 侧；主脑仍能看到 4 个插件并可能派 `code-change` / `external-publish` / `ide-review-sync`。Worker 拒收后这些任务会停在 `queued`，需用户介入。
- L2：Worker 子进程仍继承 `ANTHROPIC_*` / `CLAUDE_CODE_*`（含 `ANTHROPIC_AUTH_TOKEN`）；H4 进程物理隔离仍未做。
- L3：`workbuddy/*` 模型名在 CLI 侧报 `[claude-code:unrecognized_model]`（仅 stderr 提示，不影响执行），说明 CLI 不识别这些 ID，能力声明可能不准确。
