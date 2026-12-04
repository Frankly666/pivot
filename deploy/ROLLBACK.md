# 顶部 Magpie 工作台 · 一体安装、部署检查与回滚

## 已启用的正常 HTTPS 入口（2026-12-04）

- `https://franklynxu-any82.devcloud.woa.com/pivot2/` 已接通本机 8441 与 `/magpie/`；真实 Chromium 验证原生 iframe、无 blocked、无 pageerror。
- 新增 `/etc/nginx/dsh-gateway/39-pivot2-frontend.inc`（源模板 `deploy/pivot2-live.inc`），`/pivot2/api/` 只到 Pivot2 8441，不影响旧 `/pivot/` 和其他 `/api/`。
- `/etc/nginx/dsh-gateway/18-magpie-web.inc` 只在官方 location 增加 `frame-ancestors 'self'`、nosniff、same-origin referrer，保留鉴权/写防护；原始副本为 `.artifacts/live-pivot2-18-magpie-web.before.inc`。
- 8441 以 same-origin 配置受控重启；旧 `.test` 3643/3644 测试入口已停。Magpie PID 9233 未重启，供应商/Key/同步未改。
- 回滚：恢复上述 Magpie include 副本，删除独立 `39-pivot2-frontend.inc`，`nginx -t` 后才可 reload；8441 如需恢复旧测试模式须另行明确操作，不影响 Magpie。

当前默认拓扑是**每台机器自己的 Magpie + 同源 `/magpie/`**。本目录含已用于隔离验收的安装器/独立 Nginx，以及未启用的共享 HTTPS 片段。生产 Magpie 与共享 Nginx 未修改。

## 一体安装

```bash
cd /data/workspace/TencentProject/pivot2
./install.sh
```

完整说明见 `deploy/INSTALL.md`。空环境新装使用固定官方版本和 SHA-256，输出 Web Key 的**文件路径**而非秘密。已有实例只读发现版本/PID/同进程端口/匿名鉴权；完整复用安装需管理员提供 `0600 --model-token-file`，不读取已有供应商或 Web Key。

默认本机入口为 `http://127.0.0.1:3645/pivot2/`，只监听回环。该模式要求浏览器也在服务器上；远程只有明文 HTTP 时不得开放管理登录。普通用户不需要域名、证书、hosts 或 SSH 隧道。

## 已有受信 HTTPS 入口（待授权，未启用）

`deploy/pivot2-shared-ingress.example.conf` 提供 `/pivot2/`、`/pivot2/assets/` 与 `/api/` 的待审查片段，复用现有 `/magpie/`、`/_magpie/`。要求：

1. 保留旧 `/pivot/`，不能指向旧仓；Pivot2 后端配置 `PIVOT_MODEL_CONSOLE_MODE=same-origin`、`PIVOT_MODEL_CONSOLE_BACKEND=http://127.0.0.1:3430`。
2. `/api/` 只到 Pivot2，管理 API 只经 `/magpie/api/*`；官方登录路径与 Cookie Path 不改鉴权。
3. Pivot2 `frame-src 'self'`、`frame-ancestors 'none'`；Magpie 允许 `frame-ancestors 'self'` 并仅移除拒绝嵌入的 X-Frame-Options。保留官方写防护，不读 iframe 内部状态。
4. 浏览器绝不直连 3425；远程明文 HTTP 不启用管理登录。
5. 检查 `nginx -t`、匿名 `/magpie/api/state` 401、Pivot2 `/api/health` 200、workbench DTO ready，再另行授权 reload。

这些步骤**本次未执行**，共享 Nginx 和旧 `/pivot/` 无改动。

## 隔离回滚

```bash
./install.sh --home <isolated-home> --runtime <isolated-runtime> --stop
```

只处理有 Pivot2 所有权元数据、PID/命令行/HOME 校验通过的自有进程；已有 Magpie 从不进入停止分支。Nginx 原生 PID 与 Pivot2 控制权记录分离，不能凭普通 PID 文件发信号。`--restart` 只重启自有服务，配置/供应商/密钥不重置。

## 应用回滚

- 清空 `PIVOT_MODEL_CONSOLE_MODE` / `PIVOT_MODEL_CONSOLE_BACKEND` 可关闭默认同源模式；不影响模型目录、Ledger 和总控台。
- 删除 `registry/workbench.ts`、`features/workbench/` 与 AppShell 工作台宿主/入口增量，可撤去顶部工作台。不要回滚并行 Composer、附件、任务引用和回合改动。
- 同源应用适配是 `ModelCatalog.console_dto()` 的受信分支；独立 HTTPS 管理源继续由 `PIVOT_MODEL_CONSOLE_URL` / `PIVOT_PUBLIC_ORIGIN` 使用。
- 不卸载、不重启、不改配置已有 Magpie，不删除用户自行保存的供应商、账号或同步配置。新装测试资源只能按隔离运行目录受控停止，删除数据须另行明确授权。

## 历史双域名开发验证

`magpie-workbench.local.conf`、`start-local-workbench.sh`、`local_workbench.py` 是旧私有 `.test` 双域名验证工具，不是默认交付路径。旧文档中的 hosts、CA、SSH 转发只属于历史本机测试；无需也不应要求普通用户执行。

## 证据与限制

`.artifacts/integrated/` 保存 A–D 隔离 verdict、脱敏截图与 `done-integrated.log`（DONE 8/8）。临时浏览器 Cookie 与密钥不作为交付证据。真实 OAuth 回跳、同步、真实供应商/额度、服务端会话撤销、真实用户 systemd/机器重启与共享 HTTPS 现网接线均未通过或未实测，逐项见 `docs/model-settings-verification.md`。
