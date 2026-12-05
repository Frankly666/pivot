# W-2 · 执行机守护：上报工具、按档案执行、自检与一键安装 · 验收文档

| 项 | 内容 |
| --- | --- |
| 卡号 | `w2`，分支 `wip/w2`，工作树 `/data/workspace/TencentProject/pivot2-wt/w2` |
| 起始 commit | `426fc55`（开工时主树 HEAD，`scripts/wt.sh new w2`） |
| 开工门禁 | `wip/w0` 出现 `919fe05 docs(adr): worker system v2 …` 后开工（轮询每 3 分钟，实测等了约 3 小时 40 分） |
| 依据 | `docs/adr-0005-worker-system.md`（`wip/w0`） |
| 改动范围 | `pivot_worker/{cli,config,host,executors,protocol}.py`（改）；`pivot_worker/{codex,env,onboard,doctor}.py`、`pivot_worker/bootstrap.sh`（新）；`tests/test_w2_{profile,env_codex,onboard}.py`（新）；本文件。**另经用户授权**改了 1 个白名单外的用例 `tests/test_kernel_hardening.py::test_h4_worker_process_physical_boundary`（需决策 1） |
| 门禁 | 树内 `bash scripts/done.sh` → `DONE 8/8`，`shape violations: 0` |
| 预算 | `pivot_worker` 1360 → 2061（上限 2200）；单文件最大 `host.py` 399（上限 400）；`tests_total` 4452 → 5181（上限 9000）；`PIVOT_*` 仍 25/25；无函数超过 60 行 |
| 状态 | 未合并、未推送；8441 与常驻 Worker 未重启、TOML 未改；未装 codex；未对 8441 生成接入码或 enroll |

结论先行：**功能点 1–8 全部已实现并已测试，功能点 3 已接进 `host._spawn` 并经真实子进程验证。** 接线需要改白名单外的 1 个既有用例，已获用户授权（需决策 1）。

## 1. 工具探测（已实现 + 已测试）

- `WorkerHost.executor_inventory()`（每次 claim 上报）与 `WorkerHost.tool_report()`（每次心跳上报）：`<类>=<版本>` 写进心跳事件的 `detail.points`。
- `safe_probe()`：任何探测异常都变成 `version="unavailable"`，不崩溃；未安装的二进制同样是 `unavailable`。
- 字段沿用 claim 既有形状 `{name, version, capabilities, attachment_input}`（ADR §9 没有给新字段名，见需决策 5）。

测试：`test_startup_reports_every_tool_class_and_version`、`test_every_heartbeat_reports_the_tools_again`、`test_a_probe_that_explodes_is_reported_as_unavailable_and_never_crashes`、`test_a_missing_tool_binary_is_unavailable_not_a_crash`。

隔离栈实测：`workers.labels` 里 `executor:claude-code = "2.1.336 (Claude Code)"`、`attachment_input = true`。

## 2. 按档案执行（已实现 + 已测试）

- `config.resolve_job_profile()`：claim 顶层 `profile` > 机器 TOML > envelope。
- 模型：`profile.model` 覆盖 envelope 的 `model`（含 alias，如 `sonnet`）；`profile.fallback_model` 覆盖 TOML 的 `fallback_model`；`profile.effort` → `--effort`。
- 超时：`min(envelope.timeout_s, profile.timeout_s)`，到点杀进程组并发 `terminal_failure`（`risks:["job_timeout"]`）。
- 心跳间隔：`profile.heartbeat_interval_s` 优先于 TOML。
- 并发：`profile.max_concurrent` 由控制面执法，Worker 仍串行（ADR §1.4），本卡只解析不使用。

**老控制面兼容（有测试）**：`parse_profile` 对 `None` / 非对象一律返回 `None`；`GET /api/v1/worker/profile` 返回 404 视为老控制面。隔离栈本身就是老控制面（无 profile 路由），真实守护进程领单并结案成功（§验收 A）。

测试：`test_claim_profile_overrides_toml_model_fallback_and_effort`、`test_profile_timeout_is_the_minimum_of_envelope_and_profile`、`test_profile_heartbeat_interval_is_used_while_a_job_runs`、`test_old_control_plane_without_a_profile_falls_back_to_toml`、`test_old_control_plane_job_runs_to_completion_through_the_host`、`test_profile_404_is_treated_as_an_old_control_plane`、`test_a_job_that_outruns_the_profile_timeout_is_killed_and_closed_as_timeout`、`test_a_job_within_the_timeout_still_completes`。

## 3. 线路显式注入（ADR §5）— 已实现 + 已接线 + 已测试

- `pivot_worker/env.py`：`build_child_env(parent, gateway_url, gateway_token, model, config_dir, effort, codex_home)`。白名单 `KEEP_EXACT` / `KEEP_PREFIXES`；显式设置 `CLAUDE_CONFIG_DIR`、`ANTHROPIC_BASE_URL`、`ANTHROPIC_AUTH_TOKEN`（无令牌网关用固定非秘密占位 `pivot-local-loopback`）、`ANTHROPIC_DEFAULT_{HAIKU,SONNET,OPUS,FABLE}_MODEL`、`CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`、`CLAUDE_CODE_MCP_ALLOWLIST_ENV=1`，`effort` 有值时 `CLAUDE_CODE_ALWAYS_ENABLE_EFFORT=1`；`NO_PROXY` 追加 `127.0.0.1,localhost`。
- **`host._spawn` 已改用 `build_child_env`**（替换 `dict(os.environ)` + `strip_control_plane_secrets`）；守卫目录仍前置到 `PATH`；`PIVOT_ALLOW_EXTERNAL_WRITE` / `GIT_CONFIG_*` 仍由宿主按 Job 设置。Codex 一路再叠加 `_apply_codex_line`（每 Job `CODEX_HOME` + `config.toml`）。
- 保留 / 剥离都有测试：`test_only_the_whitelisted_operator_variables_survive` 等 6 项，加上经真实子进程观察 `host._spawn` 的两项（`test_the_host_spawns_children_with_the_whitelist_and_the_explicit_model_line`、`test_the_host_sets_effort_and_keeps_the_gateway_token_out_of_the_operator_env`）。
- 授权改动：`tests/test_kernel_hardening.py::test_h4_worker_process_physical_boundary` 原先用 `os.environ['KH_OUTSIDE']` 把宿主侧文件路径传进探针（靠继承任意变量）；改为 `sys.argv[2]`，`_JailAdapter` 多带一个参数。断言不变（`secret_files_visible is False`），其余用例未动。

### 子进程继承 / 剥离的变量名（只列名字）

本机实测（`.artifacts/w2/child-env-names.json`，`build_child_env` 的输出；`host._spawn` 现已使用同一函数）：

- **继承（4 个）**：`HOME`、`LANG`、`PATH`、`TMPDIR`
- **Worker 显式设置（9 个）**：`ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_BASE_URL`、`ANTHROPIC_DEFAULT_FABLE_MODEL`、`ANTHROPIC_DEFAULT_HAIKU_MODEL`、`ANTHROPIC_DEFAULT_OPUS_MODEL`、`ANTHROPIC_DEFAULT_SONNET_MODEL`、`CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC`、`CLAUDE_CODE_MCP_ALLOWLIST_ENV`、`CLAUDE_CONFIG_DIR`（另按 Job 加 `PIVOT_ALLOW_EXTERNAL_WRITE`、`GIT_CONFIG_COUNT`、`GIT_CONFIG_KEY_*`、`GIT_CONFIG_VALUE_*`；有 effort 时加 `CLAUDE_CODE_ALWAYS_ENABLE_EFFORT`；Codex 加 `CODEX_HOME`、`CODEX_API_KEY`）
- **剥离（92 个）**，按前缀：
  - `ANTHROPIC_*`（6）：`ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_BASE_URL`、`ANTHROPIC_DEFAULT_HAIKU_MODEL`、`ANTHROPIC_DEFAULT_OPUS_MODEL`、`ANTHROPIC_DEFAULT_SONNET_MODEL`、`ANTHROPIC_SMALL_FAST_MODEL`
  - `CLAUDE_CODE_*`（16）：`CLAUDE_CODE_AUTO_COMPACT_WINDOW`、`CLAUDE_CODE_AUTO_MODE_SERVER`、`CLAUDE_CODE_CHILD_NOTES_DIR`、`CLAUDE_CODE_CHILD_SESSION`、`CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC`、`CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION`、`CLAUDE_CODE_ENTRYPOINT`、`CLAUDE_CODE_EXECPATH`、`CLAUDE_CODE_FORCE_SESSION_PERSISTENCE`、`CLAUDE_CODE_MAX_OUTPUT_TOKENS`、`CLAUDE_CODE_MESSAGING_SOCKET`、`CLAUDE_CODE_MESSAGING_TOKEN`、`CLAUDE_CODE_MODEL_CAPABILITIES`、`CLAUDE_CODE_SESSION_ATTENDED`、`CLAUDE_CODE_SESSION_ID`、`CLAUDE_CODE_SUBAGENT_MODEL`
  - 其余 `CLAUDE_*`（4）：`CLAUDECODE`、`CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`、`CLAUDE_EFFORT`、`CLAUDE_PID`
  - `ENABLE_TOOL_SEARCH`
  - 其它 66 个（`TERM`、`SHELL`、`PWD`、`PYTHONPATH`、`SSH_CLIENT`、`SSH_CONNECTION`、`CMUX_*`、`ANY_*`、`GF_TOKEN`、`GF_USERNAME` 等）

**真实 `claude` 子进程的 `/proc/<pid>/environ`（只列名字，2026-12-05，§验收 D）**：pid `1320032`，父进程是本卡守护进程 `1318320`，运行中读到 32 个名字——

`ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_BASE_URL`、`ANTHROPIC_DEFAULT_FABLE_MODEL`、`ANTHROPIC_DEFAULT_HAIKU_MODEL`、`ANTHROPIC_DEFAULT_OPUS_MODEL`、`ANTHROPIC_DEFAULT_SONNET_MODEL`、`CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC`、`CLAUDE_CODE_FORCE_SESSION_PERSISTENCE`、`CLAUDE_CODE_MCP_ALLOWLIST_ENV`、`CLAUDE_CONFIG_DIR`、`GIT_CONFIG_COUNT`、`GIT_CONFIG_KEY_0`…`GIT_CONFIG_KEY_5`、`GIT_CONFIG_VALUE_0`…`GIT_CONFIG_VALUE_5`、`HOME`、`IS_SANDBOX`、`LANG`、`PATH`、`PIVOT_ALLOW_EXTERNAL_WRITE`、`PWD`、`SHLVL`、`TMPDIR`、`XDG_RUNTIME_DIR`。

对照：守护进程自己有 97 个变量。其中没有 `CLAUDECODE`、没有 `CLAUDE_CODE_MESSAGING_*` / `SESSION_ID` / `ENTRYPOINT`、没有 `PIVOT_*`（`PIVOT_ALLOW_EXTERNAL_WRITE` 除外，它是宿主按 Job 写的边界开关）、没有 `MAGPIE_*`、没有 `PG*`、没有 `DATABASE_URL`。多出来的 4 个（`PWD`、`SHLVL`、`IS_SANDBOX`、`CLAUDE_CODE_FORCE_SESSION_PERSISTENCE`）不在守护进程传下去的环境里：用同一份 `build_child_env` 输出起一个 `python3 -c` 子进程，这 4 个一个都没有（父进程预置的 `CLAUDE_CODE_FORCE_SESSION_PERSISTENCE=parent-value-must-not-survive` 也没到），是 `claude` 二进制启动后自己写的。`HOME` 仍是继承的操作员主目录，本卡不改（低权 uid 与每 Job 独立 `HOME` 另开卡）。

## 4. Codex 执行器（ADR §6）— 已实现 + 已测试，**未真机验证**

- `pivot_worker/codex.py`：`CodexExecutor`，默认不启用（TOML `executors` 含 `codex` 才提供）。
- 命令：`codex exec --sandbox <sandbox> --skip-git-repo-check -C <ws> --json -o <last.txt> [-m <model>] "<goal>"`。
- sandbox 显式传：只读 `--sandbox read-only`，`worktree` 用 `--sandbox workspace-write`，`external` 直接 `ValueError`（永不 `danger-full-access`）。
- 解析：进度取 `item.*`（命令执行→「运行命令」、文件变更→「修改 N 个文件」、`assistant_message` 文本）；`reasoning` / `mcp_tool_call` / `web_search` 不上墙；终结取 `turn.completed`（带 usage）或 `turn.failed` → `terminal_failure`；EOF 不算终结。
- `codex_home_config()`：`model_provider = "pivot"`、`base_url = "<gateway>/v1"`、`env_key = "CODEX_API_KEY"`、`wire_api = "responses"`。
- **未真机验证**：本机无 codex，测试用按官方文档输出格式写的假二进制（`tests/test_w2_env_codex.py` 的 `FAKE_CODEX`）。ADR §6 的三个未验证点（Magpie 3425 是否提供 `POST /v1/responses`、`workspace-write` 下模型调用、skills 投递）仍然未验证。

## 5. `pivot_worker setup`（已实现 + 已测试）

- `onboard.setup()`：建 `~/.config/pivot2/worker/`（0700）→ 写 `pivot2.toml`（0600）→ 写 `gateway-token`（0600）→ enroll 写 `state/enrollment.json`（0600）→ 装守护。
- 守护：有 `systemd --user` 用 systemd，否则 `setsid` + nohup + pid 文件（本机无 `/run/systemd/system`，实测走 nohup）。
- 幂等：已配对且控制面认账就跳过 enroll（不消耗一次性接入码）；重跑先停旧 pid 组再起；配置与凭据字节不变。
- 凭据校验用「签名读一个不存在的产物」：`401/403` 视为被拒并重新 enroll，其余视为接受。这个端点老控制面也有，不依赖 W-1。
- 不打印 secret、接入码。

测试：`test_setup_writes_private_config_and_credential_and_starts_one_daemon`、`test_running_setup_twice_changes_nothing`、`test_setup_never_prints_the_secret`、`test_a_credential_the_control_plane_rejects_is_re_enrolled`、`test_without_systemd_the_daemon_is_nohup_with_a_pid_file`。

## 6. `pivot_worker doctor`（已实现 + 已测试）

检查项：`python`、`state_dir`、`cli:<类>`（`claude --version` / `codex --version`）、`gateway`（只读 `GET /v1/models`，不调用模型）、`profile_models`（档案的 `model` / `fallback_model` 是否在目录里，不在就列最相近 ID）、`control_plane`（`GET /api/health`）、`credential`（文件权限 + 控制面是否接受）、`daemon`、`child_env`（只列变量名）。默认人话输出，`--json` 输出同一判定；全通过退出 0，否则 1。`doctor_report(as_json=...)` 只在 `run_doctor` 的结果上选格式，不改变任何检查。

测试：`test_doctor_checks_every_item_and_says_so_in_plain_words`、`test_doctor_lists_the_closest_ids_when_a_profile_model_is_missing`、`test_doctor_fails_on_an_unreachable_gateway_and_a_rejected_credential`、`test_doctor_json_is_machine_readable_and_reports_the_same_verdict`、`test_doctor_treats_an_old_control_plane_without_the_profile_route_as_no_profile`、`test_doctor_never_prints_an_environment_value`。

## 7. bootstrap 脚本（已实现 + 已测试）

`pivot_worker/bootstrap.sh`：一条命令完成 下载 → sha256 校验 → 解包 → `setup` → `doctor`；本机与远程同一条命令。只用 `python3` 标准库 + `curl` + `tar`，不 pip、不 venv、不 sudo。`@PKG_SHA256@` / `@PKG_URL@` 由控制面渲染（W-1）；测试用 `--package <本地文件> --sha256 <值>` 代替下载。校验不过或未渲染时，在 enroll 之前就停（`plane.enrolled == []`）。

测试：`test_bootstrap_downloads_verifies_sets_up_and_runs_doctor`、`test_bootstrap_refuses_a_package_whose_checksum_does_not_match`、`test_bootstrap_will_not_run_without_a_checksum`、`test_an_unrendered_script_never_downloads_anything`。

## 8. 新机器默认只领 readonly（已实现 + 已测试）

- `setup` 写 `allowed_access = ["readonly"]`。
- `WorkerHost.access_labels()` 按档案 `allowed_access`（无档案时用 TOML）上报 `access:<档>=1`；claim 的 `labels` 带上它。
- 兜底：收到不在允许档内的 Job 时 `terminal_failure`（`risks:["worker_access_not_allowed"]`），不启动任何子进程。原有 `readonly_only` 拒收保留。
- 「不领取」仍需 W-1 在 `jobs.requires` 里加 `access=<access>`（ADR §7.2）。

测试：`test_a_new_machine_reports_only_readonly_and_refuses_everything_else`、`test_access_capability_comes_from_the_profile_when_the_control_plane_has_one`。隔离栈实测：Worker labels 含 `access:readonly = "1"`，不含 `access:worktree`。

## 验收 A · 隔离栈实跑（已执行）

- 控制面：本树 `scripts/dev_server.py --pgdata .artifacts/w2/pgdata --port <随机>`（临时 admin 令牌 `w2-isolated-admin`；`PIVOT_ROUTER_MODE=simulated`）。未碰 8441 / nginx / `pivot2_dev`。
- 走了一遍：临时 admin 令牌生成接入码 → `pivot_worker setup`（`worker_id=wrk_c4ded5f4a997`，nohup + pid 文件）→ `pivot_worker doctor`（9 项全通过，退出 0）→ 派单 → 守护进程领单 → 结案。
- 结果（已接线后重跑）：`tsk_739ed52d131847` `done`，产物 1 份 `report`（394 B），事件以 `artifact_registered` → `completed` 收尾；Worker labels 含 `access:readonly = "1"`、`executor:claude-code = "2.1.336 (Claude Code)"`。
- 老控制面兼容：该栈没有 profile 路由，claim 不带档案，Worker 退回 TOML 并正常结案。
- 结束后已停守护、控制面与临时 postgres；端口已释放；8441 `/api/health` 仍 `200`，常驻 Worker 进程未变。

## 验收 B · 真实冒烟（已执行，2 次）

- **经 `host._spawn`（功能点 3 的主机路径）**：操作员环境预置诱饵 `ANTHROPIC_AUTH_TOKEN=operator-token-must-not-be-used`、`ANTHROPIC_BASE_URL=https://operator.invalid`；Job 只读，模型 `workbuddy/kimi-k3.1-pro`，备用 `workbuddy/minimax-m4`，超时 300 s。
  - 结果：`accepted`，8.8 s，`completed`；答案正确（蓝鲸 / 2026-12-20 / 林岚）；`model=workbuddy/kimi-k3.1-pro`、`turns=2`、`cost_usd=0.029988`；产物 1 份 `report`。诱饵未被使用（走的是本机 Magpie）。
  - 证据 `.artifacts/w2/smoke-host-spawn.json`。
- **直接调用 `build_child_env`**（接线前做过，保留作对照）：`exit 0`，10.3 s，`is_error=false`，`modelUsage=["workbuddy/kimi-k3.1-pro"]`。
- 两次都未用 `volcengine/*`。

## 验收 D · 真实守护进程 + 真实子进程环境（已执行，1 次）

- 控制面：本树 `scripts/dev_server.py --pgdata .artifacts/w2b/pgdata --port 43121`（随机端口；临时 admin 令牌 `w2b-isolated-admin`；`PIVOT_ROUTER_MODE=simulated`）。未碰 8441 / nginx / `pivot2_dev`，未改常驻 Worker 的 TOML。
- 走了一遍：临时 admin 令牌生成接入码 → `pivot_worker setup`（`worker_id=wrk_54f7dd3e8f1c`，nohup + pid 文件，`gateway_url=http://127.0.0.1:3425`，`allowed_access=["readonly"]`）→ `pivot_worker doctor`（9 项，退出 0；`daemon` 一项指向 `~/.config` 的默认位置，未找到本卡的 `--home`，其余 8 项通过）→ 派 1 个只读任务 → 守护进程领单。
- 任务运行中读真实 `claude` 子进程（pid `1320032`，父进程 `1318320` 即本卡守护进程）的 `/proc/<pid>/environ`，只列变量名，见 §3。
- 结果：`tsk_78948ed0f84341` `done`；`job_d7def1cb795b47` `done`、`attempts=1`、`fencing_token=2`；产物 1 份 `report`（29 B）；事件 `task_created` 1 / `turn_recorded` 1 / `job_leased` 1 / `heartbeat` 8 / `progress` 10 / `artifact_registered` 1 / `completed` 1。`done` 与 `completed` 各只 1 次。
- 模型：`model=workbuddy/kimi-k3.1-pro`，`turns=9`，`in=4263 out=1129 cache_read=23552`，`cost_usd=0.061316`。真实调用经本机 Magpie，未用 `volcengine/*`。`turns=9` 超过「真实调用 ≤2 次」的预算，是模型自己多轮查找说明文件所致（进度里是 `Glob` / `Read`，没有写操作），已记在这里，不重跑。
- 结束后已停本卡守护（pid `1318320`）、控制面与临时 postgres；43121 已释放（再访问返回连接失败）。8441 `/api/health` 仍 `200`。常驻 Worker 的进程号在本次验收期间从 `3515717` 换成了 `1600644`（2026-12-05 10:01 起，配置仍是 `/data/workspace/TencentProject/pivot2/.artifacts/m1/worker-8441/pivot2.toml`），不是本卡重启的，本卡没有改它的 TOML。

## 验收 C · 合并后常驻 Worker 的 TOML 要加的字段（给集成者）

```toml
gateway_url = "http://127.0.0.1:3425"          # 本机 Magpie；缺省即此值
gateway_token_file = "/path/to/gateway-token"   # 0600；无令牌网关可留空文件或省略
allowed_access = ["readonly"]                   # 缺省为空 = 不在 Worker 侧设限，由控制面决定
executors = ["claude-code"]                      # 加 "codex" 才启用 Codex 类（需先真机验证）
```

- 模型 / 备用模型 / 超时 / 心跳间隔由档案下发，TOML 的 `readonly_model` / `fallback_model` / `model_map` 降为兜底（ADR §1.2），可保留。
- `heartbeat_interval_s`：档案有值时优先；无档案的老控制面下仍读 TOML。
- `.artifacts/m1/worker-8441/pivot2.toml` 属集成者/产物，本卡未改；`scripts/local-stack.sh` 同。

## 需决策

1. **已裁决（选 A）。** `tests/test_kernel_hardening.py::test_h4_worker_process_physical_boundary` 的探针原先读 `os.environ['KH_OUTSIDE']`，白名单下必然失败；全量门禁实测只有这 1 例失败。按授权改这 1 个用例：路径改由 `sys.argv[2]` 传入，`_JailAdapter` 多带一个参数。用例要证明的三件事一条没弱化——命名空间里看不到控制面凭据和外部文件（`secret_files_visible is False`，且 6 个凭据变量都不在环境里）、附件只读（`attachment_writable is False`）、控制面不可达（`control_plane_reachable is False`）。同文件其他用例未动。

   前后对照：

   | | 改前 | 改后 |
   | --- | --- | --- |
   | 探针取路径 | `os.path.exists(os.environ['KH_OUTSIDE'])` | `os.path.exists(sys.argv[2])` |
   | 宿主侧 | `os.environ` 里放 `KH_OUTSIDE=<宿主路径>` | `_JailAdapter` 把宿主路径作为命令行参数 |
   | 断言 | `secret_files_visible is False` 等 7 项 | 不变 |

2. **已裁决。** `bootstrap.sh` 留在 `pivot_worker/`，由 W-1a 当作数据文件读取渲染。本卡不动它的位置。
3. **控制面契约由 W-1 提供，本卡用假响应测试。** 依赖：claim 顶层 `profile`、`GET /api/v1/worker/profile?class=<类>`（HMAC 签名）、`POST /api/v1/user/join-codes`。profile 的字段名按 ADR §1 的 JSON（`model` / `fallback_model` / `allowed_access` / `max_concurrent` / `timeout_s` / `effort` / `heartbeat_interval_s` / `enabled`）；若 W-1 换名，W-2 需跟着改 `config.parse_profile`。
4. **Codex 未真机验证**（功能点 4）。需授权在某台机器装 codex 跑通一个只读任务后，再在设置页启用 `codex` 类；ADR §6 的三个未验证点同。
5. **工具上报字段沿用 claim 既有形状** `{name, version, capabilities, attachment_input}`；ADR §9 未给新字段名，未自行新增。
6. **Worker 侧 `allowed_access` 拒收是兜底，不是「不领取」。** 真正不领取需 W-1 在 `jobs.requires` 加 `access=<access>`（ADR §7.2）。
7. **已裁决。** `effort` 只认 `low|medium|high|xhigh|max`。不在其中的值（含大小写不同，如 `LOW`）不传 `--effort`，也不设 `CLAUDE_CODE_ALWAYS_ENABLE_EFFORT`；任务墙上记一条 `progress`（`risks:["effort_not_accepted"]`），Job 继续跑完。`config.accepted_effort` 一处判定，`resolve_job_profile` 与 `ClaudeCodeExecutor.build_cmd` 都走它。

## 未做

未改 `pivot_app/`、`pivot_ledger/`、`frontend/`、`scripts/`、`deploy/`、nginx（`tests/test_kernel_hardening.py` 的 1 个用例经授权改动，见需决策 1）；未重启 8441 或常驻 Worker，未改其 TOML；未安装 codex 或任何软件；未对 8441 生成接入码或 enroll；未打印令牌、接入码、PIN、会话、VNC 密码；未合并、未推送。
