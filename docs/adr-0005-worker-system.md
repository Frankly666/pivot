# ADR-0005 · 执行机体系 v2：工具类档案、一键接入、模型线路、能力匹配与隔离

| 项 | 内容 |
| --- | --- |
| 状态 | **Accepted**（2026-12-05，M2-I3 集成者卡合并 `wip/w0` 后由用户裁决；5 条「需用户决定」见文末裁决行） |
| 日期 | 2026-12-05 |
| 范围 | 只写文档。实现拆成 W-1 内核 / W-2 Worker / W-3 前端 / W-4 部署（待授权），见 §10 |
| 关联 | ADR-0001/0002/0003/0004；`docs/worker-hardening-verification.md`、`docs/m1-worker-verification.md`、`docs/m1-route-verification.md` §8、`docs/m1-loop-runbook.md` §2、`Agent.md` §4/§5/§6 |
| 行号口径 | 以本分支基线 `402c27f` 为准（与主树 `426fc55` 相同的文件直接引用）。`pivot_app/api/{user,worker}.py`、`pivot_app/plugin/loader.py`、`pivot_app/turns.py` 已被 M2-0（`73cf535`）改动，括号内给主树行号 |
| 门禁 | 本树 `bash scripts/done.sh` → `DONE 8/8`、`shape violations: 0`（实测） |

## 0. 本轮只读实测（除注明外均为本轮命令输出）

- 本机 `curl -sS -m 5 http://127.0.0.1:8441/api/health` → `200 {"ok":true,"contract":"pivot2","plugins":4}`；域名 `curl -sS -m 8 https://franklynxu-any82.devcloud.woa.com/pivot2/api/health` → `200`，响应头 `cache-control: no-store`、`x-accel-buffering: no`（HTTP/2）。
- 域名无凭据：`POST /pivot2/api/v1/admin/join-codes` → `401`；`POST /pivot2/api/v1/worker/enroll`（假接入码）→ `401`；`GET /pivot2/api/v1/user/workers` → `200`。三条都到达了应用层，说明非浏览器客户端能过域名网关。
- `claude --version` → `2.1.336 (Claude Code)`；`command -v codex` → 未安装；`python3 --version` → `3.11.6`；`id -un` → `root`；`ls /run/systemd/system` → 不存在（有 `systemctl` 二进制但没有 systemd）。
- `unshare -Ur true`、`unshare -Urm true`、`unshare -Urn true` → 退出码均为 `0`；`/proc/sys/user/max_user_namespaces` → `1011545`；`id nobody` → `uid=65534`。
- `curl -sS -m 5 http://127.0.0.1:3425/v1/models` → `{"object":"list","data":[…166 项…],"has_more":false,…}`；前缀 `auto` 23 / `volcengine` 15 / `cursor` 85 / `workbuddy` 43；含 `workbuddy/kimi-k3.1-pro`、`workbuddy/minimax-m4`、`workbuddy/hy4flash`、`cursor/claude-opus-5-5@300k`。
- `ss -ltn`：`127.0.0.1` 上有 `3425`、`3430`、`8441`；`3080`（dsh 门禁上游）未监听。
- 操作员环境变量**仅名字**：6 个 `ANTHROPIC_*`、16 个 `CLAUDE_CODE_*`、`CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`、`CLAUDE_EFFORT`、`CLAUDE_PID`、`CLAUDECODE`、`ENABLE_TOOL_SEARCH`。
- `scripts/check_shape.py --json`（本树）：`pivot_ai` 119 / `pivot_loop` 158 / `pivot_ledger` 1709 / `pivot_tools` 45 / `pivot_app` 1778 / `pivot_worker` 1360，`core_total` 5169/8000，`tests_total` 4132/9000，`frontend_src_total` 3333/8000，`frontend_css_total` 641/2000，`frontend_css_files` 4/4；表 9、折叠字段 4。按门禁正则统计的 `PIVOT_*` 变量名恰好 **25 个（上限 25）**。
- `git worktree list`：`pivot2-wt/m2-2`（`wip/m2-2`，前端泳道在途）、`pivot2-wt/w0`（本卡）。
- 官方文档：`code.claude.com/docs/en/env-vars`（WebFetch 成功）。Codex 的 `developers.openai.com/codex/{noninteractive,config-file/config-advanced,agent-approvals-security}` WebFetch 返回 403，相关事实取自搜索结果对官方页面的摘录，**未在本机验证**（本机无 codex）。

保留的不变量：表仍 9 张、任务折叠字段仍 4 个、SSE 仍 6 种、`pivot_worker` 仍只用标准库、Worker 只主动出站、控制面不持 SSH key、默认不 push/merge。

## 1. 三层：机器 / 工具类档案 / 模型线路

**结论**

| 层 | 是什么 | 存哪 | 谁定 |
| --- | --- | --- | --- |
| 机器 | `pivot_worker` 守护：接入、心跳（空闲靠 claim 轮询）、上报装了哪些工具及版本 | `workers` 表（已有）+ 机器上 `~/.config/pivot2/worker/`（0700） | 机器自己上报 |
| 工具类档案 | `claude-code`、`codex` 各一份：默认模型、备用模型、允许权限档、单机并发、超时、思考程度、心跳间隔 | `settings(namespace="executor", key=<类名>)`，**不加表、不加列** | 用户在设置页改，全局一份 |
| 模型线路 | 每台机器自己的本地 Magpie `127.0.0.1:3425`（地址与令牌） | 机器 TOML（`gateway_url`、`gateway_token_file`） | 机器；档案里**不存**网关地址与令牌 |

档案值（`settings.value` 是 JSONB，`pivot_ledger/schema.py:194`；写入走唯一写口 `Ledger.upsert_setting`，`pivot_ledger/api.py:378-384`）：

```json
{"model": "workbuddy/kimi-k3.1-pro", "fallback_model": "workbuddy/minimax-m4",
 "allowed_access": ["readonly"], "max_concurrent": 1, "timeout_s": 900,
 "effort": "low", "heartbeat_interval_s": 5, "enabled": true, "updated_at": "…"}
```

1. **下发**：claim 响应在 envelope 之外加顶层 `profile`（只含本次 Job 所属工具类的已解析档案）。现状 claim 响应是 `{**envelope, "lease_token": …}`（`pivot_app/api/worker.py:96`），`lease_token` 已是 envelope 的同级兄弟，加 `profile` 不动 `envelope_hash`（`pivot_ledger/placement.py:63`、`pivot_ledger/tasks.py:91`）。另加 `GET /api/v1/worker/profile`（同样 HMAC 签名）供 `setup`/`doctor` 在没有 Job 时读。
2. **优先级**：档案 > 机器 TOML（`readonly_model`/`fallback_model`/`model_map`，`pivot_worker/config.py:29-30,50-52`）> 内置默认（`pivot_worker/executors.py:204-205`）。TOML 的模型字段降为兜底，`model_map` 与 alias 退役：命令行只传完整网关 ID，避开 `executors.py:200-203` 记录的「`--model sonnet` 经继承的 `ANTHROPIC_DEFAULT_SONNET_MODEL` 落到网关拦截的模型、502 重试到超时」。
3. **档案与 plugin.yaml 谁说了算**：档案赢。4 个插件都写死 `runner.model`（`plugins/*/plugin.yaml:13`），若插件赢，档案对现有插件等于没配。`runner.model` 只在档案缺行时作兜底。
4. **并发**：控制面强制。`claim_job` 现在只看 `free_slots <= 0`（`pivot_ledger/placement.py:83-84`），从不看 `workers.capacity`（该列只在 enroll 与投影里出现，`pivot_ledger/api.py:276`、`pivot_ledger/views.py:102`）。W-1 在 `claim_job` 里按 `worker × 工具类` 统计 `leased` 并与 `min(workers.capacity, profile.max_concurrent)` 比较；`capacity` 由 presence 更新。Worker 仍串行（`pivot_worker/host.py:176` 恒报 `free_slots=1`），多线程执行推迟到 M3。
5. **超时**：Worker 侧硬墙钟 `min(envelope.timeout_s, profile.timeout_s)`，到点杀进程组并报 `terminal_failure`（`risks:["job_timeout"]`）。envelope 早就有 `timeout_s`（`pivot_ledger/tasks.py:88`）而 Worker 从不读（`pivot_worker/` 内无 `timeout_s`）。
6. **心跳间隔**：进档案，默认 5 秒（保住 M1-F「取消后 3 秒子进程归零」，`docs/m1-loop-runbook.md:91-93`）。代价：每个运行中的 Job 每分钟 12 条 `events`（`pivot_ledger/guard.py:210-213`）和 12 行 `idempotency` nonce（`pivot_ledger/api.py:284-290`，从不清理；`NONCE_RETENTION_SECONDS` 定义了没用，`pivot_app/settings.py:16`）。W-1 顺手在 `expire()` 里按该常量删过期 nonce。

**否掉**

- 新建 `executor_profiles` 表：9 表上限是硬门禁（`scripts/check_shape.py:368`），档案是低频小 JSON，`settings` 够用。
- 档案写进 envelope：会改 `envelope_hash`，返工时 `_spawn_rework_job` 复制旧 envelope（`pivot_ledger/tasks.py:112-114`）会把过期档案带进下一轮。
- 逐台 TOML 为主：这正是要替掉的东西。
- Worker 自报并发、自己限制：操作员可控的客户端不能当执法点，且 `ChildGroupRegistry` 无锁（`pivot_worker/procguard.py:230-260`）。
- 控制面计时：心跳会续租（`pivot_ledger/guard.py:175`），租约过期杀不掉活着的 Job。
- 档案里存网关地址/令牌：模型线路按机器隔离，存全局会让一台机器的令牌走另一台的网关。

## 2. 接入：一键接本机 + 复制提示词接远程

**结论**

1. **user 接口新增接入码**：`POST /api/v1/user/join-codes`（一次性、30 分钟、可撤销；服务端固定 `uses=1`、`ttl_s=1800`，不接受客户端传参），`GET` 列出未用尽的（只给 `code_id`/创建时间/过期时间/剩余次数），`DELETE /api/v1/user/join-codes/{code_id}` 作废。同时在途上限 5 个。沿用现有 `settings(namespace="join_code")` 行（只存 `sha256_text(code)`，`pivot_ledger/api.py:259-263`），加 `code_id`/`created_by`/`note`。
2. **为什么能放 user 接口**：今天 user 接口**没有鉴权**，且已经能做的事严格更多——发消息派单、批门禁、读产物、恢复被暂停的 Worker（`pivot_app/api/user.py:70,180,191,292`；主树 `:187,292,297,390`），实测无凭据 `GET /pivot2/api/v1/user/workers` 就是 `200`。而接入码能做的事更少：只能让一台新机器登记成 Worker，Worker 只能领账本已准入的 Job（策略档位 `pivot_ledger/tasks.py:71-73`、外部批准 `pivot_ledger/placement.py:40-47`，加上 §7 的能力过滤）。反面是 admin 令牌：静态共享、默认值 `test-admin-token`（`pivot_app/settings.py:56`），现行 runbook 让人 `cat` 出来贴进 curl（`docs/m1-loop-runbook.md:107-118`）——把更 powerful 的凭据发到远程机器和聊天里，才是真的变差。**但这不是「安全」，只是「不比现在差」**：真正的缺口是 user 接口无鉴权（ROADMAP M3「现网鉴权」）。一旦加上鉴权，这三个路由必须要求已认证会话并把 `created_by` 绑到该会话。
3. **bootstrap + 包**：`GET /api/v1/user/worker-bootstrap.sh`（`text/plain`，脚本内嵌 `PKG_SHA256`）与 `GET /api/v1/user/worker-package`（`pivot_worker/*.py` 的确定性 tar.gz，排序、固定 mtime/权限，照 `pivot_app/plugin/loader.py:73-81` 的打包方式；响应头 `X-Pivot-Sha256`）。设置页显示同一个 sha256。只用 `python3` 标准库 + `curl`/`tar`，不 pip、不 venv、不 sudo；要求 Python ≥ 3.11.4（`tomllib`；`tarfile` 的 `filter="data"`，`pivot_worker/protocol.py:105`；本机 3.11.6）。两个路由不含秘密，可匿名取。
4. **`pivot_worker setup`**：建 `~/.config/pivot2/worker/`（0700）→ 写 `pivot2.toml`（0600：`server_url`、`name`、`state_dir`、`gateway_url`、`executors`、`heartbeat_interval_s`）→ 配对写 `enrollment.json`（0600，沿用 `pivot_worker/cli.py:16-27`）→ 拉档案并自检 → 装守护。守护：有 systemd 才用 `systemd --user`（判定：`/run/systemd/system` 存在且 `systemctl --user` 3 秒内有应答），否则 `setsid nohup … &` + pid 文件（与 `scripts/local-stack.sh:85-92` 同法）。本机实测没有 `/run/systemd/system`，走 nohup。幂等：先停旧 pid 组再起；已配对且控制面认账就跳过 enroll。
5. **`pivot_worker doctor`**（只读，不调用模型）：Python 版本；状态目录权限；启用类的 `claude --version` / `codex --version`；`GET {gateway_url}/v1/models` 可达且 `data` 非空；档案的 `model`/`fallback_model` 在目录里（不在就列出最相近的 ID）；`GET {server}/api/health` 与一次签名的 `GET /api/v1/worker/profile`；守护进程存活；隔离能力（`setpriv` / `unshare -Ur true`）只报告不强制。全部通过退出 0，否则退出 1 并逐项写明。只打印变量名，不打印值。
6. **本机与远程同一条命令**：`curl -fsSL {server}/api/v1/user/worker-bootstrap.sh | bash -s -- --server {server} --join-code {code} --executors {executors}`。控制面不替用户起进程（无入站、不持 SSH key）。
7. `{server}` 是控制面根地址，Worker 端点为 `{server}/api/v1/worker/*`（`pivot_worker/protocol.py:43-46,63`）：本机 `http://127.0.0.1:8441`，远程 `https://<本机域名>/pivot2`（nginx 把 `/pivot2/api/` 整段反代到 8441 的 `/api/`，见 §4）。

**否掉**

- 接入码留在 admin 接口：远程 AI 需要 admin 令牌，等于把 root 凭据贴进提示词。
- 为接入码单开一个「操作员」鉴权层：为一个路由新增一套凭据概念，而 `/user/*` 仍裸奔。
- 让控制面在服务端执行 `pivot_worker setup`（「一键接本机」的另一种理解）：控制面不能入站到执行机，且本机那台也只是把命令贴到终端。
- 走 `pip install pivot2`：会拉 fastapi/sqlalchemy 等，违反 `pivot_worker` 零依赖（`scripts/check_shape.py:24,34`）。
- sha256 只放响应头不显示：远程 AI 无法把校验值和界面上的对照。

## 3. 远程提示词模板（全文）

变量：`{server}` 控制面根地址；`{join_code}` 一次性接入码；`{executors}` 逗号分隔的工具类（如 `claude-code` 或 `claude-code,codex`）。模板正文落在 `pivot_app` 代码里，**不得出现** `devcloud`、`franklynxu`、`qqvip` 等门禁词（`scripts/check_shape.py:53-62,173`），下面已是可落库的措辞。

```text
把这台 Linux 机器接入 Pivot2 的执行机体系。控制面：{server}。一次性接入码：{join_code}。要启用的工具类：{executors}。

所有命令都在本机执行。不要把本机 3425 端口暴露到机器之外（不要放行防火墙、不要加反向代理、不要挂到公网预览）。不要打印任何令牌、口令或密钥的值。遇到失败就停下，把失败的那条命令和报错原文贴回来；不要绕过（不要改用明文 HTTP、不要跳过 sha256 校验、不要手写凭据文件）。

1. 装模型网关 Magpie。用 Knot skill 87637（腾讯开发机 AI 代理栈）：`knot-market skill install 87637 -y`，再按该 skill 的默认方案（Magpie + WorkBuddy）执行 `bash "$STACK_INSTALL" --base magpie --host <本机对外域名> --yes`。本机已有 Magpie 就跳到第 2 步。完成后 `magpie status` 应显示网关在 127.0.0.1:3425。
2. 让本机跟随主控的模型目录（保证模型 ID 与控制面一致）。按该 skill 的 references/magpie-fleet.md：先信任主控证书；若本机还没开同步，用同一组凭据 `magpie webdav on`；然后依次 `magpie webdav follow on`、`magpie webdav set usage=yes`、`magpie webdav auto 3`、`magpie webdav now`。同步地址、用户名、口令向用户索取，不要写进对话。确认「本机」是「跟随服务器」；若提示会把本机配置推上服务器，立即 `magpie webdav undo` 并停止。
3. 装 CLI 并指向本机网关：`magpie finalize`（会把 Claude Code 与 Codex 切到 127.0.0.1:3425）。之后 `claude --version`（以及启用 Codex 时的 `codex --version`）要有输出。
4. 接入 Pivot2：
   curl -fsSL {server}/api/v1/user/worker-bootstrap.sh | bash -s -- --server {server} --join-code {join_code} --executors {executors}
   脚本只用 python3 标准库、curl 和 tar：下载 pivot_worker 包并校验 sha256、写 0600 凭据、装守护进程（没有 systemd 时自动用 nohup + pid 文件）。
5. 自检：~/.config/pivot2/worker/bin/pivot-worker doctor
   必须全部通过：CLI 版本、Magpie 可达、档案里的模型在 Magpie 目录中、控制面可达、守护进程存活。doctor 只读 /v1/models，不调用模型。
6. 回报四件事：worker_id；工具类与 CLI 版本；doctor 每一项的通过/失败；守护方式（systemd --user 或 nohup）。不要输出接入码、凭据、同步口令、网关 key。
```

依据：skill 本体 `~/.claude/skills/devcloud-agent-stack/SKILL.md:24,50,71,121,128`（Knot id 87637；`--base magpie`；`magpie finalize` 把 Claude Code/Codex 切到 `127.0.0.1:3425`；「绝不把 3425 暴露到公网或公共预览」）；`references/magpie-fleet.md`（从机必须「跟随服务器」，顺序 `follow on` → `now`，反了会把从机旧勾选写上主控；同步范围含 providers/settings/profiles）。本机已有 `~/.config/dsh-stack/magpie-sync.credentials` 与 `/etc/nginx/dsh-gateway/37-magpie-sync.inc`（只核对了文件存在，未读值），可作主控。

**否掉**

- 模板里内嵌同步口令：提示词会进聊天记录，和接入码叠在一起；改成第 2 步向用户索取。
- 让远程 AI 自己挑模型或改档案：模型 ID 必须与控制面档案一致，档案只在设置页改。
- 在模板里写 `export ANTHROPIC_BASE_URL=…` 之类：模型线路由 Worker 显式注入（§5），远程 AI 不碰环境变量。

## 4. 远程可达：走现有 nginx `/pivot2/api/`

**结论**

1. 远程 Worker 直接用现有 `location ^~ /pivot2/api/`（`/etc/nginx/dsh-gateway/39-pivot2-frontend.inc:16-27`，源模板 `deploy/pivot2-live.inc:33-45`）：整段反代到 `127.0.0.1:8441/api/`，无 `auth_request`、无 UA/CSRF 门。**实测非浏览器客户端可过**（§0）：health `200`、无令牌 admin `401`、假码 enroll `401`、user `200`。
2. Worker 面可以留在域名上：`/api/v1/worker/*` 每请求 HMAC + nonce + 时间戳（`pivot_app/api/worker.py:40-58`），签名覆盖 `method|path|ts|nonce|body_hash`，nginx 不改 path，客户端签的也是 `/api/v1/worker/claim`（`pivot_worker/protocol.py:27-32`）。长轮询 25 秒（`pivot_app/settings.py:14`）小于 `proxy_read_timeout 3600s`；产物上限 20 MiB（`pivot_app/api/worker.py:127`）小于 `client_max_body_size 50m`（`/etc/nginx/conf.d/dsh-gateway.conf:34,48`）。
3. **在 nginx 挡掉 `/pivot2/api/v1/admin/`：推荐做**，写成待授权卡 W-4。现状 admin 四个路由（channels / plugins reload / join-codes / revoke，`pivot_app/api/admin.py:32-72`）在域名上可达，只靠 `X-Admin-Token`；接入码改走 user 接口、吊销改走 user 接口后，admin 在域名上**没有任何用途**。写法：在 `^~ /pivot2/api/` 之前加 `location ^~ /pivot2/api/v1/admin/ { return 404; }`（nginx 取最长 `^~` 前缀；用 404 不确认存在）。回滚：删该块，`nginx -t && nginx -s reload`。这是现网改动，**未执行**。
4. **dsh 门禁现在开不了**：`/__dsh_gate` 的上游 `127.0.0.1:3080` 实测未监听，`deploy/pivot2-live.inc:3-18` 里那段 `auth_request` 注释若直接启用会 fail-closed，把远程 Worker 也一起挡掉。结论：W-4 只做第 3 条；user 接口鉴权留给 M3。

**否掉**

- 给 Worker 面加 IP 白名单：源地址会变，锁死的代价大于收益，且已有 HMAC。
- 现在就启用 `auth_request`：上游没起，且 Worker 无法携带浏览器 Cookie。
- 为远程 Worker 新开端口/新路由：现有前缀已整段反代，够用。

## 5. 模型线路显式注入：子进程不继承操作员的模型环境

**结论**：把 `pivot_worker/host.py:210-211` 的「`dict(os.environ)` + 黑名单」改成**白名单构造** `build_child_env()`，再按档案显式设置。

| 处置 | 变量 | 理由 |
| --- | --- | --- |
| 剥离 | 全部 `ANTHROPIC_*`（`AUTH_TOKEN`/`API_KEY`/`BASE_URL`/`CUSTOM_HEADERS`/`BETAS`/`MODEL`/`DEFAULT_*_MODEL`/`SMALL_FAST_MODEL`/各云厂商前缀） | 操作员凭据与模型选择；档案决定 |
| 剥离 | 全部 `CLAUDE_CODE_*`（含 `MESSAGING_TOKEN`/`MESSAGING_SOCKET`/`SESSION_ID`/`ENTRYPOINT`/`EXECPATH`/`CHILD_SESSION`/`CHILD_NOTES_DIR`/`FORCE_SESSION_PERSISTENCE`/`MAX_OUTPUT_TOKENS`/`AUTO_COMPACT_WINDOW`/`MODEL_CAPABILITIES`/`SUBAGENT_MODEL`/`EFFORT_LEVEL`/`ALWAYS_ENABLE_EFFORT`） | IDE 桥凭据、会话身份、操作员的窗口/输出/思考设置 |
| 剥离 | `CLAUDECODE`、其余 `CLAUDE_*`（`CLAUDE_EFFORT`/`CLAUDE_PID`/`CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`）、`ENABLE_TOOL_SEARCH` | 嵌套会话标记与操作员开关；`ENABLE_TOOL_SEARCH` 会把 Grep/Glob 变成模型找不到的延迟工具（`pivot_worker/executors.py:195-197`） |
| 剥离 | `CODEX_*`、`OPENAI_*` | 同理；Codex 的 provider 由 Worker 写 |
| 剥离（建议同批） | `SSH_AUTH_SOCK`、`GIT_ASKPASS`/`SSH_ASKPASS`/`GIT_SSH_COMMAND`、`GH_TOKEN`/`GITHUB_TOKEN`/`GLAB_TOKEN`、`AWS_*`、`KUBECONFIG` | 只挡 `gh`/`glab` 子命令和 `pushurl` 不够（`pivot_worker/guardrails.py:23-54`）；操作员的外部凭据不该进 Job |
| 保留 | `PATH`（前置守卫目录）、`HOME`、`LANG`/`LC_*`、`TZ`、`TMPDIR`、`LD_LIBRARY_PATH`、`XDG_*`、`HTTPS_PROXY`/`NO_PROXY`（追加 `127.0.0.1,localhost`）、`NODE_EXTRA_CA_CERTS`/`SSL_CERT_FILE` | CLI 运行、TLS 与代理；`HOME` 的隔离见 §8 |
| 显式设置（Claude） | `CLAUDE_CONFIG_DIR`（已有，`host.py:214`）、`ANTHROPIC_BASE_URL=<gateway_url>`、`ANTHROPIC_AUTH_TOKEN=<网关令牌；无令牌网关用固定非秘密占位>`、`ANTHROPIC_DEFAULT_{HAIKU,SONNET,OPUS,FABLE}_MODEL=<profile.model>`、`CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`、`CLAUDE_CODE_MCP_ALLOWLIST_ENV=1`、`CLAUDE_CODE_ALWAYS_ENABLE_EFFORT=1`（仅 effort 有值时）；命令行 `--model`/`--fallback-model`/`--effort` | 模型与用量只走本机 Magpie 与档案 |
| 显式设置（Codex） | `CODEX_HOME=<state_dir>/codex/<job_id>`（目录先建好）、`CODEX_API_KEY=<网关令牌或占位>`；`$CODEX_HOME/config.toml` 写 `model_provider = "pivot"` 与 `[model_providers.pivot]`（`base_url = "<gateway>/v1"`、`env_key = "CODEX_API_KEY"`、`wire_api = "responses"`） | 官方文档：provider 键在项目级 `.codex/config.toml` 被忽略并告警，只能在用户级/`$CODEX_HOME` |

依据：Claude Code 官方环境变量页——`ANTHROPIC_API_KEY` 在 `-p` 模式总是优先于订阅并以 `x-api-key` 发送；`ANTHROPIC_AUTH_TOKEN` 走 `Authorization: Bearer`；`ANTHROPIC_MODEL` 被 `--model` 覆盖；`ANTHROPIC_DEFAULT_HAIKU_MODEL` 也用于后台功能；`CLAUDE_CODE_EFFORT_LEVEL` 优先于 `--effort`；`CLAUDE_CODE_ALWAYS_ENABLE_EFFORT` 让未识别模型也发 `effort`；`CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` 关遥测与功能开关拉取；`CLAUDECODE`/`CLAUDE_CODE_CHILD_SESSION` 标记嵌套会话。本机实测操作员环境有 6 个 `ANTHROPIC_*`、16 个 `CLAUDE_CODE_*`（硬化时是 7 个，`docs/worker-hardening-verification.md:75`），现有黑名单（`pivot_worker/guardrails.py:13-20`）一个都不剥。`doctor --show-env` 只打印名字。

**否掉**

- 继续加黑名单：每出一个新变量就漏一次，而「不继承操作员模型环境」是肯定句。
- 继承操作员 token、只覆盖 `ANTHROPIC_BASE_URL`：token 仍是操作员的，且可能回落操作员的订阅。
- 用 `ANTHROPIC_MODEL` 传模型：被 `--model` 覆盖，alias 又会经 `ANTHROPIC_DEFAULT_*` 落到网关不认的模型。
- Codex 用 `danger-full-access`：见 §6。

## 6. Codex 执行器

**结论：内置适配器 `CodexExecutor`（新文件 `pivot_worker/codex.py`），默认不启用；不用 TOML 执行器。**

现有 TOML 执行器不够用，逐条对照（`pivot_worker/executors.py:374-419`）：

| 需要 | TOML 执行器 | 事实 |
| --- | --- | --- |
| 按档案传模型 | `args_template` 只能格式化 `{goal}`、`{workspace}`（`:397`） | 无 `{model}`/`{access}`/`{config_dir}`/`{attachment_dir}` |
| 探测是否装了 codex | `probe()` 恒返回 `version="toml-1.0"`（`:392-393`） | 机器没装也会上报 `executor:<name>`，领单后才失败 |
| 合法终结回执 | 只认 `{"kind": …}` 的 JSON 行（`:362-371`），EOF 不算 | Codex `exec --json` 给的是 `turn.completed`/`turn.failed`，没有 `kind`；无回执 + exit 0 会被判 `terminal_failure`（`host.py:277-279`） |
| 人话进度 | 非回执行原样上墙（`:407-410`） | JSONL 会直接刷到任务墙 |
| 隔离配置目录 | `build_cmd` 忽略 `config_dir`/`plugin_dir`（`:395-398`） | 无法设 `CODEX_HOME` |
| 能被发现吗 | `discover_executors(extra_dirs)`（`:422-433`），而 `host._discover` 不传目录（`host.py:161`） | 运行中的 Worker 根本扫不到 TOML 执行器 |

命令形状（官方非交互文档；本机未验证）：`codex exec --sandbox read-only --skip-git-repo-check -C <ws> --json -o <last.txt> -m <profile.model> "<goal>"`。`--json` 的 stdout 是 JSONL（`thread.started`/`turn.started`/`item.*`/`turn.completed`/`turn.failed`/`error`；item 类型 `assistant_message`/`reasoning`/`command_execution`/`file_change`/`mcp_tool_call`/`web_search`）；最终结论取 `-o` 文件；`--skip-git-repo-check` 必须带（只读 Job 的 `scratch/<job_id>` 不是 git 仓库，`pivot_worker/workspace.py:22-24`）；`--output-schema` 可选。

只读用哪个 sandbox 参数：**`--sandbox read-only`**（值域 `read-only` / `workspace-write` / `danger-full-access`）。官方页说 `exec` 默认只读且不询问批准，但旧分支文档说默认 `danger-full-access`，所以**显式传**。`worktree` 档用 `--sandbox workspace-write`；`external` 档 Worker 直接拒收，永不 `danger-full-access`。适配器解析：进度取 `item.*`（命令执行→「运行命令」、文件变更→「修改 N 个文件」），终结取 `turn.completed`（带 usage）或 `turn.failed` → `terminal_failure`；`probe()` 跑 `codex --version`。

`plugin.yaml` 的 `runner.executor` **允许列表**：`executor: [claude-code, codex]` 表示「任一」。现状是单值 `str`（`pivot_app/plugin/loader.py:22`；主树 `:24`），校验用 `_NAME_RE`（`:114`；主树 `:120`），有 `skills` 时要求 `== claude-code`（`:118`；主树 `:124`），`tasks.py:92` 写 `requires=[…, f"executor:{spec.executor}", …]`，`turns.py:28` 传 `executor=`。`_labels_match` **不支持 `executor:a|b`**：`k=v` 走全等（`pivot_ledger/placement.py:20-23`），无 `=` 走「键存在且非假」（`:24-27`），`executor:a|b` 会被当成一个不存在的键。

配套改动（W-1）：`jobs.requires` 的元素允许是「字符串（全满足）」或「字符串数组（任一满足）」；`_labels_match` 与 `loader._labels_ok`（`loader.py:136`；主树 `:142`）合并成一个公开纯函数 `labels_satisfy`；envelope 的 `executor` 同为字符串或数组；Worker 按清单顺序取自己装有且档案允许该权限档的第一个类。清单上限 3 个类。有 `skills` 的清单必须包含 `claude-code`；Codex 的 skills 投递（`$CODEX_HOME/skills/`）未验证，验证前 Codex 类只接不带 `skills` 的插件。

Codex 的三个未验证点（都要真机）：Magpie 3425 是否提供 `POST /v1/responses`（`wire_api` 现只支持 `responses`）；`workspace-write` 下模型调用是否受影响；skills 投递方式。

**否掉**

- TOML 执行器 + 包装脚本把 `turn.completed` 翻成回执：每台机器要装 `jq`，模型线路藏进 shell 脚本，门禁测不到。
- `executor:a|b` 字符串语法：会渗进 `requires` 的每个消费点；数组由 pydantic 校验。
- 每个类复制一份插件（`research` / `research-codex`）：主脑目录翻倍，能力过滤后更难解释。
- Worker 不看清单、自己挑类：会让 Codex 机器跑声明了 claude-code 专有 skills 的插件。

## 7. 能力匹配：改成「不领取」

**结论**

1. **Worker 上报权限能力标签**：`access:readonly=1` / `access:worktree=1` / `access:external=1`，由档案 `allowed_access` 推出（不是由 `readonly_only` 布尔）。标签合并在 `pivot_app/api/worker.py:84-86`（主树同），`readonly_only` 的领取后拒收（`pivot_worker/host.py:304-307`）保留作兜底。
2. **Job 的 `requires` 带权限**：`pivot_ledger/tasks.py:92` 追加 `access=<task.access>`。`k=v` 匹配已存在（`pivot_ledger/placement.py:20-23`），所以「不领取」不需要新的匹配语义——今天缺的只是 `requires` 里没有 access、Worker 也没上报（`docs/m1-worker-verification.md:120-123`）。不匹配的 Job 继续 `pending`（`placement.py:106-107`），不再「领了再拒 → `failed`」。
3. **主脑可见插件按在线能力过滤**：`online_worker_labels(db, now, window_s)`（`pivot_ledger/views.py` 新增只读查询）→ `PluginRegistry.catalog_lines(routable)`（`loader.py:188`；主树 `:194`）→ `pivot_app/runner.py:200` 与纠错提示 `:135`；`find_unknown_plugins` 也只用可承接集合（`runner.py:127`），模拟主脑 `runner.py:240` 同步。在线 = `!revoked && !paused && last_seen_at` 在窗口内；窗口取 `max(4 × 心跳间隔, 120s)`，与租约和静默看门狗对齐；只过滤不缓存。带附件的消息还要求 `attachment_input`。
4. **必须先修的漏洞**：`workers.last_seen_at` 只在 claim 时更新（`pivot_ledger/placement.py:92`、`api.py:296`），事件摄取不更新——Worker 跑长 Job 时会被判离线，能力从目录里消失。W-1 在 `ingest_event_in_tx` 里对已接受事件更新 `last_seen_at`（`pivot_ledger/guard.py:230` 已加载该 Worker 行）。
5. `agent/rules/routing.md` 加一句：目录为空或没有合适插件时，如实说明「当前没有可承接的执行机」并 `answer`/`clarify`，不硬派。

**否掉**

- 只在派单后快速失败：主脑已经说了「已派给 code-change」，`external` 门禁还会误开（`docs/m1-route-verification.md:203`）。
- 建单时写「无执行机」提示到 `next_action`：会过期（Worker 稍后上线），且折叠字段不能加。
- 把 `readonly_only` 直接当标签上报：它只是 Worker 的一个开关，能力应由档案决定。

## 8. 隔离

**结论：远程机上线前必须有「低权 uid」这一层；命名空间与回环收敛等 M3。**

现状：子进程与 Worker 同 uid（本机是 root），cwd 在本 Job 工作区，但绝对路径可读其他 Job 的工作区与附件（`docs/worker-hardening-verification.md:74`）。只读档也不等于不能读别的文件——`Read` 工具可读任意绝对路径，报告产物上传时不脱敏（`pivot_app/api/worker.py:139-142` 只按 sha256 落盘；脱敏只作用于事件摘要与 detail，`pivot_ledger/guard.py:224-225`）。所以「远程机只接只读」不能替代隔离。

| 方案 | 评价 | 结论 |
| --- | --- | --- |
| 低权 uid（`setpriv --reuid=<每 Job uid> --regid --clear-groups --no-new-privs`） | 内核级文件边界；Worker 是 root 时约 30 行；工作区/配置目录/临时目录 chown 给该 uid、0700，Job 结束删目录并归还 uid | **推荐，默认** |
| 命名空间（`unshare --user --map-root-user --mount` + `pivot_root` 到只读最小根） | 不需要 root，能把宿主路径整个藏掉；构造复杂，CLI 在最小根里的兼容性未验证 | 非 root Worker 的 M3-B 方案 |
| 每 Job 工作区 | 已有（`scratch/`、`worktrees/`，`pivot_worker/workspace.py:17-37`），但同 uid 下不是边界 | 必要不充分；补 Job 结束清理 |
| 网络命名空间 | 会切断到宿主 `127.0.0.1:3425` 的模型线路 | 不用 |

**远程机上线前必须做（W-1/W-2）**：§5 显式注入与剥离；§7 能力标签与不领取；`doctor`；档案 `allowed_access` 默认只有 `readonly`；低权 uid 落地并通过「跨 Job 不可读」测试（把 `tests/test_worker_hardening.py:247` 现在证明「能读到别的 Job」的用例改成证明「读不到」）。每 Job 的 `HOME`/`TMPDIR` 指到工作区内。`procguard` 的身份标记要同步：现在取 `Path(cmd[0]).name`（`pivot_worker/host.py:219`），命令变成 `setpriv … claude` 后 `cmd[0]` 是 `setpriv`，必须显式传执行器名（`procguard.py:143-150,163-172`）。

**可以等 M3**：非 root Worker 的 userns `pivot_root`；回环收敛（Job 在控制面所在机器上能无凭据访问 `127.0.0.1:8441` 的 user 接口——这是既有缺口，靠 user 接口鉴权关，不靠沙箱）；产物 GC；容器驱动。

**未验证（需真机）**：`claude` 二进制能否被该 uid 读执行；`/data/workspace` 路径是否可遍历；chown 后的 worktree 里 git 是否可用（`safe.directory=*` 已设，`guardrails.py:50`）；`setpriv` exec 后 `PR_SET_PDEATHSIG` 是否保留（`procguard.py:40-56`）。

残余风险要说清：uid 降权后，Job 仍能读全机 world-readable 文件、能出网（`worktree` 档有 Bash）、能访问本机回环服务。「隔离」不等于「可以跑不可信代码」。

**否掉**

- 只靠「每 Job 目录 + CLI 拦截」：10 号文档 §7 的口径是「仅有临时目录或 CLI 拦截不算隔离」。
- 用 `nobody` 这一个共享 uid：并发或残留目录会互相可读。
- 远程机先开 `worktree` 再补隔离：见「需用户决定 1」。

## 9. 设置页「执行机」的接口契约

全部在 `/api/v1/user/*` 下，只加可选字段；改完必须重导出 `docs/contracts/openapi.json`（`tests/test_m20_contract.py:68` 逐字比对）。

| 路由 | 请求 | 响应 |
| --- | --- | --- |
| `GET /executor-profiles` | — | `{known_classes:[…], profiles:{<类>:{model,fallback_model,allowed_access[],max_concurrent,timeout_s,effort,heartbeat_interval_s,enabled,updated_at}}}` |
| `PUT /executor-profiles/{class}` | 头 `X-Command-Id`；体同上（不含 `updated_at`） | 存下的档案；`422` 非法；未知类 `404` |
| `GET /workers`（扩展） | — | 现有 `WorkerView`（`pivot_app/api/user.py:75-82`；主树同）+ `online:bool`、`classes:[…]`、`cli_versions:{类:版本}`、`access:[…]`、`host:str` |
| `POST /workers/{id}/pause` `/resume` | — | 现有 `WorkerPauseResult`（`:163`；`402c27f` 无此类，直接返回字典） |
| `PATCH /workers/{id}` | `{name}`（≤128，`schema.py:178`） | `{id,name}` |
| `DELETE /workers/{id}` | — | `{id,revoked:true}`（= 吊销；行保留供审计；已领 Job 的事件会 401，租约 ≤120s 后回收） |
| `POST /join-codes` | `{classes:[…]?, note?}` | `{code_id, join_code, expires_at, uses:1, ttl_s:1800, command, prompt, package_sha256}`；`join_code` 只此一次 |
| `GET /join-codes` | — | `[{code_id, created_at, expires_at, remaining, note}]`（不含码值） |
| `DELETE /join-codes/{code_id}` | — | `{code_id, revoked:true}` |
| `GET /worker-bootstrap.sh` | — | `text/plain` 脚本（内嵌 `PKG_SHA256`） |
| `GET /worker-package` | — | `application/gzip`；头 `X-Pivot-Sha256` |

- `prompt`/`command` 由后端渲染（§3 模板 + §2 命令），前端只展示，不写 `pivot_worker` 等字面量（`scripts/check_shape.py:320` 禁后端包名进前端）。
- 档案里的模型 ID **不在控制面校验**是否存在于本机 Magpie 目录（每台机器的目录不同）；由该机器的 `doctor` 校验。设置页可把本机目录当提示，不当门禁。
- **新机器上线经现有 runtime SSE 推给界面**：不新增第 7 种事件。`POST /api/v1/worker/enroll` 成功、用户对机器做暂停/恢复/改名/移除、以及在线状态翻转时，`bus.publish("runtime", {"paused":…, "workers": list_workers(db), "reason":…})`。`runtime` 不受会话过滤（`pivot_app/sse.py:53`），前端 `transport.ts:174` → `AppShell.tsx:97` → `store.ts:78`；后者改为「`payload.workers` 存在则整表替换，`paused` 缺省时保持原值」。在线翻转由 `_expire_loop`（15 秒，`pivot_app/main.py:37-45`）和 claim 路径各自比较前后在线集合后发布，只在翻转时发，不随心跳发。
- 前端落点：新面板 `frontend/src/features/settings/ExecutorsPane.tsx`，注册进 `frontend/src/registry/settings.ts:19-21`；样式加进 `frontend/src/styles/mission.css`（现有 `settings-*` 都在这里；**CSS 文件数已 4/4**，不能新开文件）；网络只走 `frontend/src/lib/transport.ts`。

**否掉**

- 新增 `worker` SSE 事件：违反「6 种 SSE」。
- 把档案并进 `GET /user/settings`：那是主脑模型与暂停的载荷，执行机是另一类配置。
- 前端把机器列表存 localStorage：`features/` 禁存储（`check_shape.py:307`），且列表以服务端为准。

## 10. 拆卡、依赖与预算

| 卡 | 泳道 | 文件白名单（互不重叠） | 依赖 |
| --- | --- | --- | --- |
| W-1 内核 | 内核 | `pivot_ledger/{placement,guard,tasks,views,api,types}.py`；`pivot_app/api/{user,worker}.py`、`pivot_app/api/executors.py`（新）、`pivot_app/api/__init__.py`、`pivot_app/plugin/loader.py`、`pivot_app/turns.py`、`pivot_app/runner.py`、`pivot_app/onboarding.py`（新）、`pivot_app/main.py`、`agent/rules/routing.md`、`plugins/*/plugin.yaml`、`docs/contracts/openapi.json`；测试只新增 `tests/test_w1_*.py` | 无（先冻结契约） |
| W-2 Worker | Worker | `pivot_worker/{cli,config,host,executors,guardrails,procguard,workspace,protocol}.py`、`pivot_worker/{codex,onboard,doctor,env}.py`（新）；测试只新增 `tests/test_w2_*.py` | W-1 的 claim `profile` 与 `GET /worker/profile` |
| W-3 前端 | 前端 | `frontend/src/contracts/api.ts`、`frontend/src/lib/{transport,store}.ts`、`frontend/src/registry/{settings,types}.ts`、`frontend/src/features/settings/ExecutorsPane.tsx`（新）、`frontend/src/features/shell/AppShell.tsx`、`frontend/src/styles/mission.css`、`frontend/tests/w3-*.test.ts`（新）、`tests/test_w3_frontend.py`（新） | W-1 的 user 接口；与 W-2 可并行 |
| W-4 部署（待授权） | 部署 | `deploy/pivot2-live.inc`、`deploy/ROLLBACK.md`、现网 `/etc/nginx/dsh-gateway/39-pivot2-frontend.inc`（仅这一份，须明确授权） | W-1（user 侧接入码与吊销已存在） |

顺序：W-1 →（W-2 ∥ W-3）→ 集成者卡（合并、重启 8441、把本机 Worker 迁到 `pivot_worker setup`）→ W-4。W-1/W-2 合并后需要一张集成者卡，`scripts/local-stack.sh` 与 `.artifacts/m1/worker-8441/pivot2.toml` 属集成者/产物，不在任何卡的白名单里。

在途冲突（实测）：`pivot2-wt/m2-2` 在途且占前端泳道，**W-3 必须等它收口**；「在途卡 ≤ 3」意味着 W-1 开工前在途数要是 2（w0 + m2-2）。

预算影响（实测基线见 §0；主树 `426fc55`：`pivot_app` 2017/2500、`core_total` 5408/8000、`tests_total` 4452/9000，`scripts/shape_budget.json:8` 已由 `15a7205` 从 2000 提到 2500）：

| 项 | 现状 | W-1 后 | W-2 后 | W-3 后 | 上限 |
| --- | --- | --- | --- | --- | --- |
| 表 | 9 | 9 | 9 | 9 | 9 |
| `PIVOT_*` 变量 | 25 | 25（**不得新增**） | 25 | — | 25 |
| `pivot_ledger` | 1709 | ~1860 | — | — | 2500 |
| `pivot_app` | 1778（主树 2017） | ~2150（主树 ~2390） | — | — | 2500 |
| `pivot_worker` | 1360 | — | ~1960 | — | 2200 |
| `core_total` | 5169（主树 5408） | ~5570 | ~6170 | — | 8000 |
| 前端 TS/CSS | 3333 / 641 | — | — | ~3680 / ~720 | 8000 / 2000 |
| CSS 文件 | 4 | — | — | 4 | 4 |
| 测试 | 4132（主树 4452） | ~4850 | ~5250 | ~5350 | 9000 |

单文件上限：Python ≤400 非空行、函数 ≤60 行（`check_shape.py:80-81`），TS ≤300 行（`:297`）。因此新路由放 `pivot_app/api/executors.py` 而不是继续长 `api/user.py`（主树已 322 行）；`CodexExecutor` 放 `pivot_worker/codex.py`（`executors.py` 已 354 行）；`setup`/`doctor`/环境白名单各自成文件。`pivot_worker` 仍零第三方依赖。

**否掉**

- 把 bootstrap 脚本模板放 `deploy/` 或 `scripts/`：`scripts/*` 是集成者专属；放 `deploy/` 会让控制面运行时依赖部署目录。
- 为接入码加 `PIVOT_*` 环境变量：25/25 已满，要么不加，要么先删一个再写 ADR。

## 新增概念 / 删除概念

- 新增：工具类档案（`settings` 的一行）、接入码的 `code_id`/`created_by`、Worker 标签 `access:*`、`jobs.requires` 的「任一」数组、claim 响应顶层 `profile`、`GET /api/v1/worker/profile`、Codex 执行器类、每 Job uid。都不是表、不是任务状态、不是 SSE 种类、不是环境变量。
- 删除：`model_map` 与模型 alias（`executors.py:200-203,231-236`）、「模型写在每台机器 TOML」、「领取后拒收作为主路径」、「操作员模型环境继承」。
- 净行数：见 §10 预算表（估）。

## 需用户决定（5 条）

1. **远程机接 `worktree`（改代码）档是否在隔离落地前一律关闭。** 推荐：是。远程档案默认 `allowed_access: ["readonly"]`，`worktree` 只在低权 uid 落地并通过「跨 Job 不可读」测试后对本机开放；控制面所在机器的 Worker 继续只接只读。
2. **W-4（nginx 挡 `/pivot2/api/v1/admin/`）是否授权。** 推荐：授权，改动只有 `location ^~ /pivot2/api/v1/admin/ { return 404; }` 一块，同步进 `deploy/pivot2-live.inc`，回滚是删块 + `nginx -t && nginx -s reload`。
3. **Codex 是否允许在一台机器上装并做一次真机验证。** 推荐：W-2 交付适配器但默认不启用；等用户授权在某台远程机装 codex 跑通一个只读任务后，再在设置页启用 `codex` 类。本 ADR 不安装、不调用。
4. **能力过滤后 `external-publish` 对主脑不可见（没有 Worker 上报 `access=external` 时）。** 推荐：接受。用户说「发到外部」会得到一句说明而不是审批卡；这比先开审批卡再无人执行诚实。
5. **`runner.executor` 用列表（任一）还是每个类复制一份插件。** 推荐：列表（上限 3）。复制会让主脑目录翻倍，且过滤后更难解释。

**裁决（2026-12-05，M2-I3，用户授权）**：1 远程先只读 = 是；2 nginx 挡 admin = 待用户授权（W-4）；3 Codex 暂不启用；4 接受；5 executor 用列表（≤3）。

## 明确未做

未改任何代码、未改 nginx、未重启 8441 或 Worker、未生成接入码、未 enroll、未安装 codex、未调用模型、未打印令牌/口令。`tests/`、`scripts/`、`Agent.md`、`AGENT_CONTEXT.md`、`docs/ROADMAP.md`、`docs/BOARD.md`、`pyproject.toml` 均未碰。
