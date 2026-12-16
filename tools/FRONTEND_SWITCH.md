# 维护者验证：停机切换已签名的前端

仅限 Linux x86_64 上的实例所有者在本机执行。适用于已用同一可信基础环境首装的实例，不是另一种安装方式，也没有浏览器更新按钮、HTTP 控制接口或自动停机功能。

**先确认适用范围。** 原版和目标必须使用同一独立固定的公钥和基础环境摘要，数据库版本为 `0002`，Worker 和更新协议均为 `1`。目标的版本号与序号均须升高，构建 ID 不同。除已校验的兼容性说明和版本说明外，只允许改变 `frontend/dist/index.html` 和受限的静态资源。目标必须有签名覆盖的 `reviewed`、`frontend-only`、`initial_install_only: false` 声明，实际文件差异也必须符合。未签草稿中的 `unreviewed`、`blocked`、`initial_install_only: true` **不能用于升级**，不得手工改标志绕过检查。

1. 安排维护窗口，停止同一实例的控制器，等原 Web 和 PostgreSQL 退出。保留安装目录、原档案和一致的备份。按 [暂存说明](STAGING.md) 使用当前激活身份，把已验签目标暂存到原实例的 `$INSTALL_DIR/versions`。不要直接运行其中的文件。
2. 用原可信运行环境和原参数生成计划。`SLOT` 是暂存结果中 `directory` 的最后一段（`inactive-…`），`FEED_SHA256` 是同一结果的 `feed_sha256`，不是归档摘要。

```bash
controller=("$FOUNDATION_VENV/bin/python" -I -B "$FOUNDATION/tools/first_install.py"
  --install-dir "$INSTALL_DIR" --pg-bin "$TRUSTED_POSTGRES_BIN"
  --public-key "$PINNED_RELEASE_KEY_HEX" --base-sha256 "$PROVISIONED_BASE_SHA256")
"${controller[@]}" --plan-switch "$SLOT" --feed-sha256 "$FEED_SHA256"
```

3. 对照 `current`、`version`、`build_id`、`notes` 和摘要核实这次切换。计划不会启动服务。只有实例所有者确认后才能在五分钟内传入本次完整的 `challenge`；不要自动回填。重做计划或变更原激活记录会使旧确认失效。计划和确认时都从原仓重查稳定频道和不可变 Release 元数据，但不重复下载；频道变动或查不到目标时停止，不换成另一个版本。

```bash
"${controller[@]}" --confirm-switch "$CHALLENGE"
```

确认后，控制器复用原端口和数据库，先只读核对迁移记录及表结构，不重装、不迁移。新 Web 进程启动前，控制器把原回执和精确目标持久写入 `active.json`，状态为 `switch-pending`。只有子进程身份、健康接口、原地址 `/pivot2/` 的新 HTML 和实际入口脚本都核对成功，才用新激活记录替换它。保持该控制器运行。`local-ready` 只证明本机原端口已响应新版本，内网 URL 仍须独立验证；以后正常停机再启动用 `"${controller[@]}" --resume`。

**中断处理。** 若原激活记录仍完整未变，修复启动前的问题后可用 `--resume` 启动原版。若看到 `switch-pending`，新进程可能已经写入数据库，即使没看到启动成功也不会自动回退。停止重试，保留原目录、数据库和私有日志，由维护者人工核对新写入及恢复方案；切勿删除待处理记录、复制旧回执覆盖或直接启动旧制品。

隔离测试：在含项目依赖及测试依赖的环境运行
`PIVOT_RUN_FIRST_BOOT_PG=1 python -B -m unittest discover -s tests -p 'test_frontend_switch_release.py' -v`。
可用 `PIVOT_SWITCH_PG_BIN` 指向独立的测试 PostgreSQL 二进制目录。测试使用临时密钥签名、模拟频道和前端样例，真实运行产品 API、PostgreSQL 和 Uvicorn，不证明正式发布或内网入口可用。
