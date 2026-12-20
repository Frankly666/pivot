# 顶部 Magpie 工作台与主脑选模 · M1–M4 隔离验收

## 2026-12-04 · 本机 Web Key 官方自动会话（用户后续明确授权）

- 用户明确要求打通本机管理 Key，不再要求人工登录；这不是套餐账号/OAuth。8441 配置 `PIVOT_MODEL_CONSOLE_KEY_FILE=/root/.config/dsh-stack/magpie-web.key`（原文件 0600，内容不输出），仅在同源本机模式调用官方 `POST /_magpie/sign-in`。
- 浏览器只接收官方签发的 `magpie_web_3430` 会话 Cookie，作用域 `/magpie/`，`HttpOnly + Secure + SameSite=Lax + Max-Age`；Key 和 Cookie 值不进入 DTO、前端、URL 或日志。已有会话不重复登录，远程明文 HTTP 不启用。
- 全新无 Cookie Chromium 从正常入口打开工作台：`official_login=0`、`official_nav=1`，显示 Agents/Sessions/Library/Models/Providers/Routing/Gateway/Usage/Masking/Plugins；无 blocked/pageerror。刷新后仍 `official_nav=1`、无登录表单。
- 证据：`.artifacts/integrated/live-auto-session-verdict.json`、`live-session-persistence.json`、`live-auto-session.png`。该自动会话只解决本机管理 Cookie，未登录任何真实套餐、未改供应商/订阅/同步。



- 正式入口：`https://franklynxu-any82.devcloud.woa.com/pivot2/`。真实外网 HTTPS 200，`/pivot2/api/health` 200，旧 `/pivot/` 保持 200，不占用其他项目的 `/api/`。
- 8441 后端已从旧 `magpie.pivot2.test` 改为 `PIVOT_MODEL_CONSOLE_MODE=same-origin` + `PIVOT_MODEL_CONSOLE_BACKEND=http://127.0.0.1:3430`，workbench 返回 `/magpie/`；真实 Chromium 从正常入口打开弹窗，官方 iframe 登录表单可见，无 blocked、无 JavaScript 错误。证据：`.artifacts/integrated/live-connection-verdict.json`、`live-pivot2-anonymous.png`。
- 共享 Nginx 新增独立 `39-pivot2-frontend.inc`，现有 `/magpie/` 仅增加 `frame-ancestors 'self'` 与 nosniff/referrer 安全头，官方鉴权、登录、资源和 API 路径保持不变；配置检查及 reload 已完成。
- 匿名新浏览器仍看到官方登录页，这是正常的官方鉴权，不伪造登录态、不把 Key 放进 URL/前端。已在此域名有官方 Cookie 的浏览器会直接复用；首次在新域名使用需在官方表单登录一次。真实账号登录未由助手执行。
- 远程明文 HTTP workbench 明确 blocked，提示使用受信 HTTPS；正常 HTTPS 不受影响。
- 旧 3643/3644 `.test` 入口已停用。生产 Magpie PID 9233 始终未重启，供应商、凭据和同步未修改；本次实际变化仅为 Pivot2 后端配置与上述共享入口 CSP/新路由。
- 合并态最终 `.artifacts/integrated/done-live-connection.log`：`DONE 8/8`，shape 0 violations。

## 2026-12-04 · 主脑模型目录自动读取、官方主题跟随（现网）

- 现象：打开工作台时「Pivot2 主脑模型」下拉只有「请选择模型」。原因：目录是服务端状态，首次启动为 `unverified`，此前只有点「刷新模型目录」才会向网关读取；不是未接通。
- 修复：`WorkbenchModal` 在目录为 `unverified` 时打开弹窗即读取一次（失败只记提示，不影响总控台和官方 iframe）；官方台内改供应商后仍用「刷新模型目录」手动重读。`ModelCatalogDto.message` 在已验证时给出真实数量，不再停留在「尚未刷新」。
- 全新无 Cookie Chromium 从正式入口实测：`option_count=168`（167 个模型 + 占位）、`chip=目录已验证`、`catalog_note=已从 Magpie 网关读取 167 个模型。`，请求 `/pivot2/api/v1/user/settings?refresh_models=true`。证据：`.artifacts/integrated/live-picker-verdict.json`、`live-picker-verified.png`。该目录来自生产网关 `127.0.0.1:3425` 的 `/v1/models`，只读，未改任何供应商。
- 主题：官方台外观设置为 `system` 时会跟随浏览器系统主题导致与 Pivot2 浅色不一致；iframe 地址现追加 `?theme=<pivot 主题>`（官方 `theme.js` 官方参数），不修改 Magpie 全局设置。深色浏览器上下文实测 `src=/magpie/?theme=light`、`data-theme=light`、导航可见，见 `live-light-theme-verdict.json`。
- 该版本官方会话 Cookie 值与本机 Web Key 相同（官方行为，与手工登录一致）：Cookie 为 `HttpOnly`、不进入 URL/DTO/前端/日志，JS 不可读；因此未做服务端会话撤销，仍按未实测标注。
- 合并态最终 `.artifacts/integrated/done-picker-autoload.log`：`DONE 8/8`，shape 0 violations。

## 2026-12-04 · 一体安装与同源官方 Web（当前目标拓扑）

**隔离 A–D PASS；现网启用 BLOCKED。** 所有浏览器/模型验收仅操作独立 Magpie `0.1.5565` 与假上游。生产 Magpie `0.1.4594` PID 9233 的 `gateway.json`、共享 `/magpie/` Nginx 文件哈希和进程启动时间全程未变；不代配真实供应商、不消费真实额度。

### A · 一体安装与复用

- 入口：`./install.sh`；文档 `deploy/INSTALL.md`，锁文件 `deploy/magpie-release.lock`。固定官方 `magpie-cli-linux-amd64` 版本 0.1.5565、SHA-256 `a934c87f…504c`，下载后验证摘要和二进制 `--version` 才原子安装。分发站 403 时使用锁文件内官方 GitHub 资产，同一官方 SHA-256，不跳过完整性。
- 空 HOME/独立 runtime/3525/3530/3655/8452/独立 PG 完整安装成功，入口 `http://127.0.0.1:3655/pivot2/`；匿名 `/magpie/` 与 `/magpie/api/state` 均 401，`/api/health` 200，`/api/v1/user/workbench` 返回固定 `/magpie/`。
- 真实受控重启：Magpie PID 81173 → 83012；`providers.json`、Web Key、推理 Key 的 SHA-256 重启前后分别保持 `9462a6df…588c`、`3c229c68…3a5`、`581c69e0…3a5`，Pivot2 模型保持。
- 无 `--restart` 重复安装后 Magpie PID 仍为 83012，以上哈希不变。证据 `.artifacts/integrated/install-verdict.json`、`integrated-recovery.log`、`integrated-restart-pass.log`、`integrated-idempotent.log`（运行日志位于任务临时目录）。
- 已有实例只读发现复用通过：生产版本 0.1.4594、PID 9233、3425/3430 同进程归属与匿名 401 校验通过；**已有实例完整一体安装接线未启用**，需要用户自行提供 0600 推理凭据文件，安装器不提取现有秘密。
- 当前 `systemctl --user` 为 offline。已生成三个 Pivot2 用户服务单元，但**真实用户总线托管与机器重启后自动拉起未实测**；PASS 仅指直接启动的自有进程停止/恢复。

### B · 官方弹窗与安全

证据：`.artifacts/integrated/browser-verdict.json`、`model-loop-verdict.json`、`mobile-failure-verdict.json` 与脱敏截图。

- 从 `/pivot2/` 顶部按钮打开唯一弹窗，真实官方匿名登录表单在 iframe 内显示；官方表单登录后完整原生导航出现：Sessions、Library、Models、Providers、Routing、Routing groups、Gateway、Usage、Masking、Plugins、Settings。
- 在官方 Providers 保存 `Pivot2 Isolated Fake`（仅 `127.0.0.1:3598` 假上游、合成 Key），刷新浏览器后官方会话与供应商仍在。管理请求均走同源 `/magpie/api/*`，登录走 `/_magpie/sign-in`，没有串到 `/api/v1/user/*`。
- 匿名文档/管理 API 均 401，Nginx 不代理 3525 推理端口。浏览器对 3525/3598 零请求；Pivot2 不代发管理写请求，不读取 iframe DOM/Cookie/Storage。
- iframe sandbox 只含 scripts/forms/same-origin/downloads/popups，无顶层导航。Cookie Path 不是隔离；该模式只用于单用户同等信任部署，独立 HTTPS 管理源保留给多人或不等信任场景。
- 验收 verdict/请求记录无秘密；浏览器临时 storage state 含隔离 Cookie，已移至任务私有临时目录并设 0600，不作为交付证据。官方新版登录页是 `text/plain` 401，安全判断不依赖错误的 HTML Content-Type 假设。

### C · 模型与交互

- 完整模型 ID `pivot2-isolated-fake/pivot2-isolated-fake/isolated/fake-model` 在官方配置后通过抽屉刷新并保存；最终浏览器复验显示“已保存/已持久化”，下一回合假上游收到 `/v1/messages`、模型别名 `pivot2-isolated-fake/isolated/fake-model`，合成回答 `isolated same-origin answer`。
- 最终重启后再次通过官方会话、供应商、目录、保存模型与合成下一回合；桌面草稿、附件和焦点保持。创建真实 Ledger 隔离任务 `tsk_05f8ca16a95f4f`，关闭工作台后 `接续 #tsk_05f8ca16a95f4f` 保留，见 `task-reference-verdict.json`。
- 390×844 手机弹窗宽高精确等于视口，官方导航、单 aria-modal、选模、父页关闭和焦点恢复通过。模拟 workbench 503 时提示准确，输入框与草稿可用，不拖垮总控台。
- 正式模式未配置模型提示改为“Magpie 工作台 → Pivot2 主脑模型”，不再指向已删除的设置页签。

### D · 合并态门禁

`.artifacts/integrated/done-integrated.log`：`PASS unit / shape / budget / accept (10/10 on 127.0.0.1:42183) / layer / touch (6 tests) / frontend / writes`，`DONE 8/8`，shape 0 violations。core 4148、tests 1746、前端 TS 2416、CSS 478/4 文件，九表/四折叠字段/六 SSE 不变。

### 未通过或未实测

- **现网 `/pivot2/` 与共享 `/magpie/` 接线 BLOCKED：未获启用授权，未改共享 Nginx。** `deploy/pivot2-shared-ingress.example.conf` 仅供审查，旧 `/pivot/` 未覆盖。
- 真实订阅 OAuth 外部授权回跳、真实同步、真实供应商与模型额度未执行，不计 PASS。
- 服务端会话撤销仍 BLOCKED：旧版本轮换 Web Key 后已签发 Cookie 仍有效；清 Cookie 不等于服务端撤销，不能伪称通过。
- 真实 systemd 用户总线/机器重启托管未实测；默认远程明文 HTTP 不开放管理登录，本次仅服务器本机回环 HTTP 浏览器。

---

# 历史验收：单弹窗整合与本机私有 HTTPS


日期：2026-12-03。仓库：`/data/workspace/TencentProject/pivot2`；未提交、未部署、未切换现网。旧仓与生产 Magpie `3425/3430` 未修改，生产进程 PID 9233 未重启。用户后续自行登录与配置，Pivot2 不代登录、不代配真实供应商。

## 2026-12-04 · 单弹窗整合与本机私有 HTTPS

- 设置 registry 已删除重复「模型与用量」页签，仅保留外观、安全与记忆。输入框的当前模型按钮与顶部工作台入口均打开同一个弹窗；选模作为可收合父页区域，官方 iframe 不注入、不裁切、不因开合销毁。
- 本地 `https://pivot.pivot2.test:3644/pivot/` 与 `https://magpie.pivot2.test:3643/` 由独立回环 Nginx 承载；共享 Nginx、生产 Magpie 3425/3430、供应商与登录均未改。用户授权的是最小接入，不是公网部署。
- `.artifacts/top-magpie/local-workbench-anonymous.json`：真实官方匿名登录表单显示，`single_dialog=1`、`single_close=1`、iframe 元素开合保持、官方文档只加载一次、无 JavaScript `pageerror`。
- `.artifacts/top-magpie/local-workbench-m3.json`：390×844 手机全屏、选模可用、关闭焦点恢复，草稿与附件保持。模型闭环沿用下方隔离假供应商证据，不在生产 Magpie 登录或保存测试供应商。
- 本机浏览器需自行信任 `.artifacts/workbench-private/tls/ca.crt` 并映射私有域名，或通过 SSH 转发后配置 hosts；这不是任何远程浏览器已可直接访问的声明。启动、证书边界与回滚见 `deploy/ROLLBACK.md`。
- `PIVOT_MODEL_CONSOLE_CA` 是显式本地开发证书路径，服务端只对 `.test` 管理源固定回环连接，仍验证证书链和主机名；错误证书测试拒绝连接，未关闭 TLS 校验。
- M1 服务端会话撤销限制仍 BLOCKED；真实登录、供应商、OAuth、同步和模型额度不由本次匿名验收宣称通过。最终合并门禁见 `.artifacts/top-magpie/done-workbench-local.log`。

- 顶栏「Magpie 工作台」：注册式独立组件，桌面大弹窗、手机全屏、固定关闭按钮、焦点恢复；设置中无重复模型入口。Pivot2 主脑模型、刷新目录与保存选模为工作台内可收合父页区域，官方页面始终完整保留。
- 管理源：同版本 Magpie `0.1.4594`，隔离官方 Web `3630`，经独立测试 Nginx 在同站不同主机名 HTTPS `magpie.pivot2.test:3643` 根路径承载。Pivot2 为 `pivot.pivot2.test:3644`，真实构建、uvicorn/TLS 与独立 PostgreSQL。
- 推理与供应商：隔离 Magpie 推理 `3665`；回环只读模型 ID 记录代理 `3664`；回环假供应商 `3598`。浏览器仅访问 Pivot2 与 Magpie 管理源，零推理/供应商端口连接。
- 受信测试 CA 仅安装于隔离浏览器；不忽略 TLS 错误、不关闭第三方 Cookie 保护。测试域名仅进程内映射回环。未改系统 hosts、共享 Nginx 或生产配置。

## M1 · 原版操作部分通过；会话失效子项 BLOCKED

证据：`.artifacts/top-magpie/m1-same-site-verdict.json`、`m1-m3-browser-verdict.json`、`m1-provider-saved.png`、`m3-desktop-login.png`。

- 全新浏览器从顶部弹窗打开官方页面，匿名显示官方登录表单；登录后加载官方 Sessions、Library、Providers、Routing、Gateway、Usage、Masking、Plugins、Settings 导航。
- 在官方 Providers 编辑器保存回环假供应商，刷新后仍存在；切换 Routing、Settings 正常。清除浏览器会话后回到官方登录表单，可在原弹窗重登。
- **服务端会话失效子项未通过**：`.artifacts/top-magpie/session-invalidation.json` 记录轮换隔离 `MAGPIE_WEB_KEY` 后旧 Cookie 仍显示官方导航，`pass=false`。该官方版本并非仅以 Web Key 使已签发 Cookie 失效；未找到已验证的官方撤销机制，不能用清 Cookie 结果代替服务端失效。需后续官方支持的会话撤销/过期方案，不以降低鉴权绕过。
- 旧 `.artifacts/model-settings-m1/` 的跨站失败不再代表目标同站 HTTPS 路径；继承官方 `form-action 'none'` 会阻止登录，隔离接入仅改为 `form-action 'self'`，未移除其他安全约束。
- Web 已见功能：供应商/自定义模型、路由与路由组、网关、用量/额度视图、Masking、Plugins、Settings、Sessions、Library；本测试 `--gateway` 不展示 Agents/Sessions 实际管理能力，不宣称完整桌面 Agent 控制。
- 桌面独有能力不在 Web 伪造入口：原生窗口/菜单栏托盘、系统快捷键与桌面会话/项目管理；Web 版本没有的桌面功能未做实现。
- 外部订阅 OAuth 回跳、真实账号与真实同步未执行，均为**真实授权待实测**，不计入上述功能 PASS。

## M2 · 安全隔离 PASS（隔离）

证据：`.artifacts/top-magpie/m2-security.json`、`m1-same-site-verdict.json`、`m2-m3-supplement.json`。

- 匿名管理页面与 `/api/state` 均返回 401，无管理导航内容。非受信同站父页 iframe 被 CSP 拒绝。
- 登录 Cookie 存在时，非受信同站表单提交 `/api/provider/save` 返回 403，官方写防护有效；未放宽 Cookie SameSite、CORS 或管理鉴权。
- `/api/v1/user/workbench` 只接受受信配置中的命名 HTTPS 根地址；校验匿名管理 API 401 与精确 `frame-ancestors` 后才返回 `embed_url`。HTTP、loopback、URL 凭据/路径/查询、同源或跨站配置均阻塞。
- Pivot2 `frame-src` 由 `console_origin()` 限定为受信管理源，无通配符。父页不读取 iframe DOM、Cookie 或登录状态。
- 浏览器对推理 `3665/3664`、供应商 `3598` 零请求。请求记录不保存认证头或正文；模型 ID 记录仅含方法与路径。

## M3 · 产品闭环 PASS（隔离）

证据：`.artifacts/top-magpie/m3-official-model-loop.json`、`m2-m3-supplement.json`、`m3-official-model-loop.png`。

- 官方台新增模型 `m3-isolated-fake/isolated/m1-fake-test-model` → 关闭 → Pivot2 刷新目录 → 保存 → 下一回合 `/v1/messages` 捕获该完整 ID；Magpie 下游 `/v1/messages` 到假供应商使用别名 `isolated/m1-fake-test-model`，合成直答成功。
- 桌面打开/关闭后草稿与附件不变，焦点回到「Magpie 工作台」。任务引用与附件经打开/关闭后保持，提交消息的 typed blocks 含原任务 ID 与附件，产生真实回合。
- 手机 390×844 下弹窗尺寸与视口一致，父页关闭按钮可达，关闭后焦点回入口、输入框仍在。
- 模拟工作台接口 503 时仅显示阻塞提示，Pivot2 仍在线、输入框可用。工作台失败不拖垮控制面。

## M4 · 合并态回归 PASS

命令：`bash scripts/done.sh`。独立 `.artifacts/gate-<pid>-pgdata` 数据库、随机端口、显式模拟、空网关 Token，结束清理。

最终 `.artifacts/top-magpie/done-final.log`：`PASS unit / shape / budget / accept(10/10 on 57641) / layer / touch / frontend / writes`，`DONE 8/8`。架构检查 0 violations；核心 3984 行、前端含 CSS 2720 行、CSS 449 行/4 文件，未新增表、SSE 类型、任务状态或 Router 决策。

修复合并态时发现显式模拟路由误读完整 system prompt/typed blocks，恢复用户文本提取后全部验收通过；真实 `StreamFn` 与回合模型冻结未改变。保留并行输入框、任务引用、附件和回合调度改动。

## 真实环境、部署与回滚

- **隔离环境嵌入完成；真实环境待验、未部署。** 部署模板：`deploy/magpie-workbench.example.conf`；独立接入/回滚：`deploy/ROLLBACK.md`。模板未被共享 Nginx 引用，实际切换另行授权。
- 真实私有域名、管理员入口控制、证书、OAuth 外部授权回跳、真实同步与真实模型额度仍需分别授权验证；不得据此宣称现网通过。
- 回滚不卸载、不重启或改配置生产 Magpie，不删除用户自行配置。隔离实例仅停止其独立进程，测试密钥不进入交付物。
