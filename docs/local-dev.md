# 本机开发

在干净检出的仓库根目录，用普通用户运行。需要 Python 3.12 或 3.11、Node.js 24、npm。安装器签名测试需要 PATH 中可用的 OpenSSL 3 或更新版本。首次运行需要能下载依赖。无需系统 PostgreSQL 服务、其他工作树、模型或 Worker。

```sh
./pivot doctor
./pivot dev --open
```

`dev` 在本工作树中准备 `.venv`、`frontend/node_modules`、pgserver 和 Alembic 迁移，启动回环 API（8441）与 Vite（4174），可重复执行。`--open` 通过系统浏览器进入 `http://127.0.0.1:4174/pivot2/`。未指定时用 `./pivot login` 登录。一次性链接 60 秒失效，请勿分享。页面走同源 `/pivot2/api` 代理，保留 Host、Origin 和主人身份检查。重启后保留 30 天有效的 `pivot_owner` 登录 Cookie（由 `.artifacts/dev/dev-session.json` 持久化，`0600`），无需重新登录；清除浏览器 Cookie 或删除 `dev-session.json` 后需重新运行 `./pivot login`。

编辑前端后 Vite 热更新，修改后端 Python 后 Uvicorn 重载。新增迁移或变更依赖清单后先 `./pivot stop` 再启动。停止时仅回收本工作树登记且核验过的进程，保留 `.artifacts/dev/` 下的数据库、附件和报告。日志见 `.artifacts/dev/stack.log`，含本机信息，切勿上传。启动失败先跑 `./pivot doctor` 检查端口、数据库和心跳。若发现跨工作树依赖链接，请先保留链接并移出依赖路径，不要清空其目标目录。

## 测试与构建

```sh
./pivot test backend tests/test_local_dev.py
./pivot test frontend tests/board-todos.test.tsx
./pivot test typecheck
./pivot test browser
./pivot test
./pivot build
```

`test` 依次执行 pytest、Vitest、类型检查和浏览器回归。单套测试支持追加参数。构建和正式更新（`./pivot release`）由 `scripts/pivot_production_release.py` 处理，正式更新须具备既有发布授权。

## 联调

开发服务默认忽略外部数据库和生产环境变量。启动 `./pivot dev` 时，如果检测到本机 `127.0.0.1:3425` 运行着官方 Magpie（通过 `magpie status --json` 核验），会自动创建或复用 `.artifacts/dev/magpie-gateway.key`（`0600` 专用网关 Key，不传给前端/Vite）直连本机网关，并在发现 `workbuddy/hy4std` 时默认作为主脑模型。如本机未运行 Magpie 或显式传 `--offline`，才以离线模式启动。

首次接入本机只读 Worker 时，打开「设置 → 执行器与模型」，启用 `claude-code`（只读、`workbuddy/hy4std`）并点击本机一键接入；已登记到 `~/.config/pivot2/managed-worker/pivot2.toml` 且指向 `http://127.0.0.1:4174` 的托管 Worker 会在下次 `./pivot dev` 时自动恢复。如需改用自定义网关环境，可显式传 `./pivot dev --models`（传入回环 `PIVOT_MAGPIE_URL`、`PIVOT_MAGPIE_TOKEN` 和可选 `PIVOT_ROUTER_MODEL`）；手动调试其他只读 Worker 时追加 `--worker /path/to/pivot2.toml`。

检测到本机 Magpie 后，`./pivot dev` 会自动拉起受管的 `magpie web`（`127.0.0.1:3430`，同源反代在 `/magpie/`），点击左侧栏 Magpie 图标即可在同源工作台内管理供应商、账号与路由；推理网关与模型目录继续经 `127.0.0.1:3425` 实时打通。

`scripts/dev_server.py --pgdata ...` 仍供隔离测试脚本使用，缺少开发会话保护，不应用作日常页面入口。
