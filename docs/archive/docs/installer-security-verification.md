# 一体安装器修复与 Magpie 工作台会话加固 · 验收报告

- 日期：2026-12-04
- 仓库：`/data/workspace/TencentProject/pivot2`（独立仓库，未 commit、未 push）
- 门禁：`bash scripts/done.sh` → `DONE 8/8`，`shape violations: 0`（日志 `.artifacts/installer-security/done.log`）

## 声明

- **未修改共享 Nginx**：`/etc/nginx/` 下任何文件均未改动，`/etc/nginx/dsh-gateway/39-pivot2-frontend.inc`、`18-magpie-web.inc`、`conf.d/dsh-gateway.conf` 的 mtime 保持 2026-12-04 14:24 / 12:14 / 2026-11-20 17:44。
- **未重启现网 8441 / Magpie**：8441 API（PID 501716，15:00:25 启动）、生产 Magpie（PID 408955，14:24:32 启动）、共享 nginx master（PID 1134，12-02 17:47:51 启动）启动时间均未变化。
- 只修改了授权清单内的 9 个仓库文件：`deploy/install.py`、`deploy/pivot2-live.inc`、`deploy/pivot2-shared-ingress.example.conf`、`deploy/INSTALL.md`、`pivot_app/model_catalog.py`、`pivot_app/api/user.py`（仅 `_workbench_response` 与 `/workbench` 路由）、`scripts/done.sh`（仅第 40 行）、`tests/test_integrated_install.py`、`tests/test_model_settings.py`，并新增本报告。未使用 `git reset` / `git stash`。
- 模板中的前置网关鉴权（`auth_request /__dsh_gate;`）仅为**注释形式的前置说明**，未在任何真实 Nginx 上启用。

## 改动点

### 1. `deploy/install.py`（465 行 / 非空 399 行，最长函数 55 行）

| 项 | 修复 |
| --- | --- |
| F821 必崩语句 | 删除第 373 行 `token = write_secret(path)`（`path` 未定义，任何安装走到此行必崩） |
| F841 未使用变量 | 删除 `stop()` 中第 197 行 `cmdline = ...` 赋值（保留探测 `/proc/<pid>/cmdline` 的等待逻辑） |
| 复用分支 | 抽出 `gateway_token()`：① `--model-token-file`（必须 0600 普通文件，优先级最高）→ ② 本安装自有 Key → ③ `reused_gateway_token()` 验证匿名目录 / 已有专用 Key / 官方 `gateway-key add`。从不读取或修改已有 Magpie 的供应商、账号、订阅或 Web Key |
| 随机 admin token | 新增 `admin_token()`：首次安装 `secrets.token_urlsafe(32)`，写入 `pivot2.env`（0600）；重复安装保留已有随机值；已有的 `test-admin-token` 一律替换；`pivot2.env` 权限非 0600 时阻塞 |
| 凭据文件校验 | 新增 `private_file()`：普通文件 + 非符号链接 + 0600，`write_secret` / `reused_gateway_token` / `console_key_file` / `--model-token-file` 统一使用 |
| 顺带 | 合并 `request_status` 与 `http_status`；`install()` 拆出 `service_values()` / `start_services()`；`write_env()` 以 0600 创建文件 |

### 2. 工作台自动会话边界

`pivot_app/model_catalog.py`（非空 261 行）新增：

- `same_origin_request(headers)`：仅 `Sec-Fetch-Site` 为 `same-origin` / `none` 时放行；存在 `Origin`/`Referer` 时，协议 + 主机 + 端口必须与 `Host` 完全一致；`null`、带 userinfo、不同端口均拒绝。
- `private_key_file()`：`PIVOT_MODEL_CONSOLE_KEY_FILE` 必须是 0600 普通文件，且从根到文件路径上不得有任何符号链接（防符号链接越权读取）。Key / Cookie 值仍不进入 DTO、日志或 URL。

`pivot_app/api/user.py` 的 `_workbench_response()`：

- 非同源请求 → `403` + `blocked` JSON，**不调用官方登录、不签发任何 Cookie**。
- 所有响应（含 403 与 blocked）强制 `Cache-Control: no-store`，防止代理缓存 `Set-Cookie`。
- 单用户同源 HTTPS / 回环自动会话保持可用；远程明文 HTTP 继续被既有 `console_deployment` 拦截。

### 3. Nginx 模板（仅注释，未动 `/etc/nginx/`）

`deploy/pivot2-live.inc` 与 `deploy/pivot2-shared-ingress.example.conf` 补充前置网关鉴权说明：在 `/pivot2/`、`/pivot2/api/`、`/magpie/`、`/_magpie/` 上加 `auth_request /__dsh_gate; error_page 403 = @dsh_gate_login;`（共享 `10-dsh.inc` 已定义该 internal location），并保持 API 的 `Cache-Control: no-store`。示例片段的 `/pivot2/api/` 补上了 `no-store` 与 `nosniff`。

### 4. 门禁漏网点

`scripts/done.sh` 第 40 行：`ruff check pivot_*` → `ruff check pivot_* deploy`，并追加 `--extend-select E9,F821,F841 deploy`。

**需要说明的发现**：仓库现有 ruff 配置为 `select = ["F601", "F401", "F811", "ERA"]`，不含 `F821`/`F841`。因此单纯把范围扩大到 `deploy` 抓不到未定义变量——开工时带 F821 的旧版 `install.py` 在默认配置下同样报 "All checks passed!"。追加的 `--extend-select E9,F821,F841` 只作用于 `deploy/`，让 `DONE 8/8` 真正覆盖语法与未定义变量；用旧版 `install.py` 验证会报出 `('install', 'path')` 等问题。

`pivot_worker/executors.py:93`（F841 `rework`）与 `pivot_worker/workspace.py:16`（F821 `Any`）存在同类既有问题，属本次禁改范围，**未修改、未纳入门禁**。

## 测试

| 套件 | 结果 |
| --- | --- |
| `tests/test_integrated_install.py` | 19 passed, 1 skipped（20 个用例） |
| `tests/test_model_settings.py` | 13 passed |
| 合计 | **32 passed, 1 skipped** |
| 全量 `done.sh` | `DONE 8/8`；unit / shape / budget / accept 10/10（隔离随机端口）/ layer / touch 6 / frontend / writes 全绿 |

新增覆盖（先写失败测试再修复，均已确认修复前失败）：

- 安装器：凭据文件权限/符号链接/FIFO 拒绝；`--model-token-file` 优先且必须 0600；自有实例用自有 Key；复用实例匿名目录不落盘、不触碰实例；已验证专用 Key 复用；未验证 Key 绝不被信任；符号链接 Key 绝不读取；复用 Web Key 文件需 0600 普通文件；admin token 随机、0600、幂等、替换 `test-admin-token`；全文件无未定义名（`symtable` 扫描，旧版会报 `('install', 'path')`）。
- 工作台：9 种跨站/歧义请求 → 403 且无 Cookie 且 0 次官方登录；远程明文 HTTP → 200 blocked；4 种同源/直接导航 → 正常签发 HttpOnly、Path=/magpie/ 会话；symlink / 0644 / FIFO / 目录 symlink / 缺失 Key 文件 → blocked 且 0 次登录；全部响应 `Cache-Control: no-store`；Key 不出现在响应体或 Cookie。
- `tests/` 未使用 `monkeypatch`，未写私有属性（G6b）。

## 只读实测（未改动现网）

对现有生产 Magpie（3425/3430，PID 408955）执行只读发现：`discover()` 返回 `owned=False`、版本 0.1.5583；匿名 `/v1/models` 200，官方 Web `/` 与 `/api/state` 均 401；`gateway_token()` 返回空（匿名目录可用），未创建任何 Key 文件。

## 已知限制

- 真实端到端安装（含 `npm ci` / 官方二进制下载 / 独立 PG）本轮未重跑；安装器逻辑通过单元测试与只读发现验证。
- 前置网关鉴权未在真实 Nginx 启用，需另行授权后 include + reload。
- `PIVOT_ADMIN_TOKEN` 已在安装时随机化，但 8441 当前运行实例的运行环境仍是既有配置；该进程未重启，故现网 8441 的管理口令未变更——如需生效需在授权后重启 API。
- `console_key_file` 的符号链接祖先检查覆盖了整条路径；本次实测 `/root/.config/dsh-stack/magpie-web.key` 及其祖先均无符号链接，不受影响。
