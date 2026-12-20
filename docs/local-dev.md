# 本机开发

在干净检出的仓库根目录，用普通用户运行。需要 Python 3.12 或 3.11、Node.js 24、npm。安装器签名测试需要 PATH 中可用的 OpenSSL 3 或更新版本。首次运行需要能下载依赖。无需系统 PostgreSQL 服务、其他工作树、模型或 Worker。

```sh
./pivot doctor
./pivot dev --open
```

`dev` 在本工作树中准备 `.venv`、`frontend/node_modules`、pgserver 和 Alembic 迁移，启动回环 API（8441）与 Vite（4174），可重复执行。`--open` 通过系统浏览器进入 `http://127.0.0.1:4174/pivot2/`。未指定时用 `./pivot login` 登录。一次性链接 60 秒失效，请勿分享。页面走同源 `/pivot2/api` 代理，保留 Host、Origin 和主人身份检查。重启后需重新登录，依赖临时主人身份的导航次序也会重置。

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

开发服务默认忽略数据库、模型和生产环境变量。未连接的能力会保持不可用。仅在明确获准联调时使用 `./pivot dev --models` 传入已有环境中的本机回环 `PIVOT_MAGPIE_URL`、`PIVOT_MAGPIE_TOKEN` 和可选 `PIVOT_ROUTER_MODEL`。密钥不传给前端。需要联调已在此开发库登记的只读 Worker 时追加 `--worker /path/to/pivot2.toml`，其服务地址必须为 `http://127.0.0.1:8441`。进程存在并不能证明心跳或模型推理成功。相关限制见 [工作机说明](worker-local-setup.md)。

旧命令 `scripts/local-stack.sh up|status|down` 对应 `dev|doctor|stop`，不会读取旧进程配置或自动启动旧 Worker。`scripts/dev_server.py --pgdata ...` 仍供隔离测试脚本使用，缺少开发会话保护，不应用作日常页面入口。
