# Pivot2 + 官方 Magpie 一体安装

## 命令

```bash
cd /data/workspace/TencentProject/pivot2
./install.sh
```

### 访问保护模式

安装完成后由主人选择应用访问方式。`intranet-http` 首次状态是待确认，主人用终端短期确认码在工作台设置独立密码，或明确阅读风险后跳过并获得当前浏览器的限时配对。安装器不代填密码，也不把密码写入 Nginx。入口必须关闭 `auth_basic`，并透传应用 Cookie。官方 Magpie 的 `WWW-Authenticate` 响应头应由入口隐藏，避免出现浏览器原生 Basic Auth 弹窗。隐藏挑战头不会放行任何请求，Pivot 仍按待确认、配对或密码状态拒绝业务路由。

`cloud` 仍使用 HTTPS 应用登录页，不能跳过认证。`local` 仍在本人终端首次启动时交互设置密码。三种模式都不能通过公开 HTTP 或移除应用鉴权来解决登录问题。

默认复用本机 `127.0.0.1:3425` 推理与 `127.0.0.1:3430` 官方 Web。没有实例时，按 `deploy/magpie-release.lock` 下载官方固定版本，校验 SHA-256 与二进制版本后安装；版本不兼容、端口冲突或两个端口不属于同一进程时阻塞，不杀进程、不升级、不另起实例冒充成功。

已有实例复用时优先验证匿名模型目录；目录需要鉴权则自动用官方 `gateway-key add` 创建 Pivot2 专用 Key，保存在私有运行目录。已有专用凭据则验证后复用；验证不通过的专用凭据不会沿用，也不会被读取后冒充成功。也可用 `--model-token-file /secure/path/pivot2-gateway-token` 显式提供，优先级最高，该文件必须是 `0600` 的普通文件。安装器不读取或改写已有 Magpie 供应商、账号、订阅和同步。单用户同源模式复用权限 0600 的本机 Web Key 文件，在打开工作台时调用官方 `/_magpie/sign-in` 建立 HttpOnly/Secure/SameSite=Lax、Path=/magpie/ 会话，Key 不进入 URL、DTO、前端或日志；没有可确认的安全文件时保留官方手动登录。

安装器每次安装都会生成随机 `PIVOT_ADMIN_TOKEN` 并以 `0600` 写入 `pivot2.env`，绝不沿用开发默认值 `test-admin-token`；重复安装时保留已有随机值，不会重置管理口令。`pivot2.env` 权限不是 `0600` 时安装阻塞。

## 工作台自动会话边界

- `/api/v1/user/workbench` 只有在请求是**主动同源导航**时才可能自动签发会话：`Sec-Fetch-Site` 必须为 `same-origin` 或 `none`；带 `Origin`/`Referer` 时其协议与主机（含端口）必须与当前 `Host` 完全一致。浏览器地址栏直接打开算 `none`，前端 `fetch` 算 `same-origin`。
- 其余请求（缺 `Sec-Fetch-Site`、`cross-site`、`same-site`、Origin/Referer 不同源、`null` Origin、带用户信息的 Origin）一律 `403`，响应体为 `blocked`，**不签发任何 Cookie**。
- 所有 `/workbench` 响应（含 403 与 blocked）强制 `Cache-Control: no-store`，防止代理缓存 `Set-Cookie`。
- `PIVOT_MODEL_CONSOLE_KEY_FILE` 必须是 `0600` 普通文件，且从根到文件的路径上不得有任何符号链接；不满足时返回 `blocked` 并保留官方手动登录。
- 远程明文 HTTP 继续被拦截；单用户同源 HTTPS 与本机回环访问保持可用。
- 共享 HTTPS 入口建议在 `/pivot2/`、`/pivot2/api/`、`/magpie/`、`/_magpie/` 上加前置网关鉴权 `auth_request /__dsh_gate;`，配置说明见 `deploy/pivot2-live.inc` 与 `deploy/pivot2-shared-ingress.example.conf`；本任务未修改 `/etc/nginx/`。

安装后本机浏览器访问 `http://127.0.0.1:3645/pivot2/`。该明文入口仅监听回环；远程浏览器必须使用已有受信 HTTPS 入口，不能将远程 HTTP 当管理登录方案。无需新域名、证书、hosts 或 SSH 隧道。

## 同源边界

- `/pivot2/` 与 `/pivot2/assets/` 只服务 Pivot2 构建；`/api/` 只到 Pivot2 API。
- `/magpie/` 与 `/_magpie/` 原样代理固定的官方回环 Web，保留官方登录、资源、Cookie Path 和管理 API 路径改写。
- 工作台接口只返回固定 `/magpie/`，不接受用户 URL；服务端只匿名读取官方文档和 `/api/state`，必须验证匿名管理 401。
- 推理端口永不进入 Nginx，浏览器只访问同一 Web 源。
- 单用户、同等信任部署才使用 `PIVOT_MODEL_CONSOLE_MODE=same-origin`。同源 iframe 和 Cookie Path 不是安全隔离；多人共享或应用不等信任时保留 `PIVOT_MODEL_CONSOLE_URL` + `PIVOT_PUBLIC_ORIGIN` 的独立管理源方案。
- iframe 权限为 scripts/forms/same-origin/downloads/popups，无顶层导航权限。官方外部授权由官方页面处理，真实 OAuth 回跳未实测。

## 幂等、重启与回滚

```bash
# 重复安装：复用、迁移数据库、构建，不重置密钥或供应商
./install.sh

# 只重启本安装创建且有归属记录的服务
./install.sh --restart

# 停止本安装直接启动的服务；不碰已有 Magpie 或共享 Nginx
./install.sh --stop
```

自定义 `--home/--runtime/--gateway-port/--web-port/--http-port/--api-port` 可用于隔离环境。服务环境、Web Key、推理 Key 和 PID 元数据仅存在私有运行目录；Nginx 原生 PID 与 Pivot2 控制权记录分离。重启前验证 PID、命令行和 HOME 归属，不能验证就阻塞。

有可用 systemd 用户总线时安装 `pivot2-magpie.service`、`pivot2-api.service`、`pivot2-web.service`。当前 DevCloud 容器 `systemctl --user` 为 offline，因此只验证了自有进程受控停止/恢复；真实用户总线托管与机器重启后自动拉起尚待实测，不宣称通过。

## 共享 HTTPS 入口（未启用）

`deploy/pivot2-shared-ingress.example.conf` 提供 `/pivot2/` 的待审查片段，和现有 `/magpie/` 共同使用已受信 HTTPS 虚拟主机。不得覆盖旧 `/pivot/`。需另行授权后检查、include、reload；本任务未改共享 Nginx，也未把开发机变成其他人的共享 Magpie。
