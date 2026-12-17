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

## 测试实例显式绑定测试发布源

默认（不传 `--source-channel`，或传 `stable`）只读取原仓 `/releases/latest` 的稳定正式 Release。该入口不会返回 prerelease，因此测试版不需要、也不允许被标成稳定正式版。

仅测试实例在**受管源码启动命令**上显式增加 `--source-channel test`，例如在上例末尾追加：

```sh
  --source-channel test
```

- 可选值只有 `stable`（默认）和 `test`；其他值在启动参数解析或发现阶段被拒绝。启动器把它写成进程级 `PIVOT_SOURCE_CHANNEL`，并在 fork 任何候选子进程前固定；该值进入实例私有的 `source-active.json` 绑定，改变绑定后恢复启动会被拒绝。不要把该环境变量设到生产实例或共用 shell 配置中。
- `test` 只访问同一个 `Frankly666/pivot-agent-console` 仓库的 `/releases?per_page=100`；该列表会同时含正式稳定 Release、也可能含 draft，二者直接忽略，只对 prerelease 候选逐项要求非草稿、不可变、精确 `vX.Y.Z` 标签、本仓 `html_url` 和发布时间，再按版本号选最高的；随后再用 `/releases/tags/<tag>` 精确复核该 Release 身份。不接受 URL、仓库、标签或路由输入，不跨仓，不改生产默认，`/releases/latest` 在这条路径上完全不读。
- 稳定入口仍只走 `/releases/latest` 并要求 `prerelease=False`；即使原仓存在 test Release，正式稳定入口也发现不了它。两者都继续核验仓库身份、annotated tag、精确 commit、附注说明首行的 `Pivot-Update:` 风险标记与说明文本。

### 原仓真实测试 Release 的 U1→U2 验收

1. 由维护者在**原仓**准备两个测试 Release，均勾选 prerelease、保持不可变、使用递增的 `vX.Y.Z` annotated tag；`U1` 是测试实例已安装的初始版本，`U2` 是更高版本。两个 tag 的附注说明首行分别是 `Pivot-Update: non_breaking` 或 `Pivot-Update: breaking_reversible`，第二行起写 1–4096 字符更新说明。不要发布成稳定正式 Release，也不要在本地夹具或另一个仓库替代。
2. 按上文用 `--source-channel test` 启动一个**独立的新测试实例**，初始 `--tag`/`--commit` 指向 `U1`，保留其私有 profile、数据库、可信所有者入口和校验值。服务每 300 秒从原仓测试发布源发现一次；也可在 `U2` 发布后等待下一次轮询。
3. 在真实 Linux 浏览器访问该测试实例的原地址，检查 `/pivot2/api/v1/user/release-status` 显示 `available` 且版本为 `U2`（破坏性变更需额外确认）。网页打开说明，核对本次实例、会话和确切版本后确认；浏览器不指定下载地址、命令或目录。确认会用同一路径重新验证原仓 Release、标签、commit 与说明，再由受管服务在独立目录取回并构建 `U2`，预检通过、排空旧进程后在同一地址切换，浏览器核对新提交后自动刷新。失败时保留 `U1`。
4. 对照原仓两个真实测试 Release 的 `html_url`、tag 对象与 commit 记录结果；生产实例全程不传该参数，仍只看到稳定正式 Release。

## 过程与边界

1. 服务启动后每 300 秒查询原仓库 Frankly666/pivot-agent-console 的 GitHub Release：默认最新稳定正式版，仅显式 `--source-channel test` 的测试实例查询原仓测试 prerelease（见上节）。仅推分支或打 tag 不会换版。要求不可变 Release（正式稳定入口另要求 `prerelease=False`）、递增的 `vX.Y.Z` 附注标签和准确的目标提交。标签说明首行写 `Pivot-Update: non_breaking` 或 `Pivot-Update: breaking_reversible`，第二行起为 1–4096 字符的更新说明。仓库、标签和提交身份核验不等于密码学签名。
2. 从网页打开说明，确认票据仅用于本实例、本次会话和确切版本，60 秒失效。破坏性变更要额外确认。取消不会换版。浏览器不指定下载地址、命令或目录。
3. 服务在独立目录取回该提交，核对迁移和依赖未变化，使用预备好的 Node、npm 和 Git 构建。需要能访问 GitHub API、GitHub 仓库及 npm 注册表。更改依赖、构建配置或数据库结构须另行受管升级。没有可靠字节数时仅显示实际阶段。任何缺失／无效／未授权／权限不足／限流／网络失败的 GitHub 响应（401/403/429/5xx 等）只产生「暂时无法检查」／`state: unavailable`，绝不解读为「无更新」「当前」或允许切换；现有版本继续服务。
4. 候选进程只读预检通过后，暂停新写入，最多等待已有工作 60 秒。下载、构建、预检或等待失败时保留旧版。旧进程退出后保存版本选择，再由新版接管；同一地址不变，浏览器核对新提交后自动刷新，长连接可能需要重连。新版接管后若启动失败，停止服务并检查该版本，不能假定尚未写入并自动回退。

隔离测试 `tests/test_source_switch_flow.py` 使用本地标签，替代发现、下载和构建环节，运行真实的 Pivot、HTTP 和 PostgreSQL。这不证明线上 Release、入口认证或目标服务器已就绪。
