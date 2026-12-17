# Pivot 网页换版 · 同一台服务器，同一个地址

这是受管源码服务的可选启动方式。未启用时只检查版本。每台实例仍使用自己的 PostgreSQL、Magpie 和 Worker。

## 启用条件

已准备好 Linux x86_64 非 root 实例、独立数据库和可信的所有者入口。保留原始启动目录、版本、私有配置和校验值。源码启动命令增加最后两项：

```sh
python -I -B tools/source_service.py \
  --tag "$BASE_TAG" --commit "$BASE_COMMIT" --assets-sha256 "$BASE_WEB_TABLE_SHA256" \
  --profile "$PRIVATE_PROFILE" --profile-sha256 "$PROFILE_SHA256" \
  --pg-bin "$PG_BIN" --pg-system-id "$PG_SYSTEM_ID" \
  --update-origin "$PIVOT_ORIGIN" --update-key-file "$PRIVATE_INGRESS_KEY_FILE"
```

- 来源是浏览器看到的协议、主机和非默认端口，无路径和尾斜杠。服务只监听回环地址。限可信内网；明文 HTTP 不保证传输机密性。
- 入口必须先识别实例所有者，丢弃客户端的两项同名头，仅给已授权的同源 POST `/pivot2/api/v1/user/source-update/prepare` 和 `/pivot2/api/v1/user/source-update/confirm` 注入 `X-Pivot-Update-Key` 和 `X-Pivot-Owner-Session`。保留原始 Host、Origin。前者取自独立随机密钥文件（仅服务所有者可读，32–128 字符），后者为该会话稳定的非敏感 ID（8–128 字符）；字符限英文字母、数字、下划线、短横线。不要复用管理口令，不向浏览器、日志或仓库暴露密钥。无可信入口时保持关闭。
- 首次启动仍要求已初始化、空闲、无业务数据的专用数据库。以后使用同一条启动命令，通过实例私有的 `source-active.json` 恢复所选版本，不重建配置和数据。保留原始启动目录，不要直接迁入其他实例的数据文件。

## 过程与边界

1. 服务启动后每 300 秒查询原仓库 Frankly666/pivot-agent-console 的最新稳定 GitHub Release。仅推分支或打 tag 不会换版。要求不可变正式 Release、递增的 `vX.Y.Z` 附注标签和准确的目标提交。标签说明首行写 `Pivot-Update: non_breaking` 或 `Pivot-Update: breaking_reversible`，第二行起为 1–4096 字符的更新说明。仓库、标签和提交身份核验不等于密码学签名。
2. 从网页打开说明，确认票据仅用于本实例、本次会话和确切版本，60 秒失效。破坏性变更要额外确认。取消不会换版。浏览器不指定下载地址、命令或目录。
3. 服务在独立目录取回该提交，核对迁移和依赖未变化，使用预备好的 Node、npm 和 Git 构建。需要能访问 GitHub API、GitHub 仓库及 npm 注册表。更改依赖、构建配置或数据库结构须另行受管升级。没有可靠字节数时仅显示实际阶段。
4. 候选进程只读预检通过后，暂停新写入，最多等待已有工作 60 秒。下载、构建、预检或等待失败时保留旧版。旧进程退出后保存版本选择，再由新版接管；同一地址不变，浏览器核对新提交后自动刷新，长连接可能需要重连。新版接管后若启动失败，停止服务并检查该版本，不能假定尚未写入并自动回退。

隔离测试 `tests/test_source_switch_flow.py` 使用本地标签，替代发现、下载和构建环节，运行真实的 Pivot、HTTP 和 PostgreSQL。这不证明线上 Release、入口认证或目标服务器已就绪。
