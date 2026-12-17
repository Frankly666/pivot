# 维护者说明：从原仓固定 Release 首装一个隔离实例

首装与网页更新共用**同一个原仓来源**：`Frankly666/pivot-agent-console` 已发布的、不可变的 GitHub Release，由调用方**显式传入**从 GitHub 独立读取的精确 `--tag vX.Y.Z` 与完整 40 位 `--commit`，以及 `--source-channel`（默认 `stable`，仅测试实例显式用 `test`）。仓库里不存在、也不能存在已提交的 pin／独立发行公钥／频道文件：正式 Release 的 tag 提交必须先于该 Release 的源码包生成，提交无法写入自己的包 SHA-256；此类文件若在发布前为空，正式版发布前根本无法做实机验收。下载响应自带的摘要只是要核对的元数据，不是独立信任来源。

## 当前状态与前置条件

正式稳定 Release 发布后，调用方必须先**独立**从 GitHub 读取原仓最新已发布的、不可变的非 prerelease GitHub Release，取得并独立核对它的精确 tag 与完整 40 位十六进制 commit SHA；缺参数时安装器明确停止，不回退到分支、WIP、Demo、只有标签没有 Release 的版本、旧体验包或第三方镜像。调用方必须交出：

1. 精确 `vX.Y.Z` annotated tag，以及它指向的完整 commit SHA（`/repos/{REPO}/git/ref/tags/{tag}`、`/git/tags/{sha}`）；不得从下载包、下载响应或本仓文件里读取这两个值。
2. 同仓 `/releases/tags/{tag}` 的 Release 状态：仓库 ID 与 `full_name`、公开可见、已发布、`draft=False`、`immutable=True`。`stable` 只接受 `prerelease=False` 的正式稳定版；`test` 只接受同仓 `prerelease=True` 的测试版。正式稳定入口不能看到 prerelease，测试入口不能把正式稳定版当测试源。
3. 该 Release 上传完成的 `pivot-<版本>.tar.gz` 源码制品（名字由 tag 精确推导，不以响应里出现的任意名字为准）。它的 `size` 与 `digest` 会与下载字节复核，但真正的独立权威是**该精确 commit 的 Git tree blob**：归档里每个文件都必须与该 commit 的 blob 一致，不允许链接、额外文件或执行位。

目标 Linux x86_64 主机须由部署方预备：非 root 实例所有者、可信 PostgreSQL `initdb`/`postgres`/`pg_controldata`、已配置的 Python 3.11/3.12 项目依赖、Node/npm（`frontend/package-lock.json` 固定 registry）、用户已授权的内网入口、专用 Magpie 端口，以及一个独立的私有更新入口密钥文件（0600、32–128 位 `[A-Za-z0-9_-]`，末尾最多一个换行；值与实例 `admin_token` 不同）。安装器不安装系统依赖，不读取或复制凭据，也不向日志、浏览器或仓库写入该密钥。

## 只读暂存（不启动、不切换）

在 Linux x86_64、Python 3.11 或 3.12 上，从可信检出目录调用；测试实例才追加 `--source-channel test`：

```bash
python -m tools.stage_release --root "$PRIVATE_STAGE" \
  --tag "$INDEPENDENTLY_READ_TAG" --commit "$INDEPENDENTLY_READ_COMMIT"
```

- 目录由当前用户拥有、权限 0700、路径不能有符号链接。不传公钥、私钥、令牌或 pin 文件。
- `release_identity(tag, commit, channel)` 只读原仓 `/repos/{REPO}`、`/releases/tags/{tag}`、`/git/ref/tags/{tag}`、`/git/tags/{sha}`，核对仓库 ID/可见性、Release 的 immutable/draft/prerelease 状态、annotated tag 与传入 commit；`archive_identity()` 从该 Release 的 assets 选出唯一精确名字的源码制品，并核对 `state`、`size`、`digest` 与 `browser_download_url`。
- 从 `github.com/{REPO}/releases/download/{tag}/{name}` 或 GitHub 资产 CDN 下载该归档，重新计算完整 SHA-256；只接受普通文件、无链接、无额外条目。随后 `git fetch` 同一附注标签并逐文件比对归档 blob 与 Git blob。缺参数、状态不符或字节/Git 树不符即停止。
- 标准输出为 JSON，`directory` 是全新的 `inactive-*` 目录，含 `payload/` 与 `identity.json`（仅记录本次调用的身份，不是信任锚）。这一步不激活服务、不改数据库或配置，也不是用户第二种安装方式。

## AI 首装调用

这一步由执行 README 安装提示词的 AI 处理，前置条件见上。正式实例命令（`--source-channel` 省略即 `stable`）：

```bash
"$FOUNDATION_VENV/bin/python" -I -B "$FOUNDATION/tools/first_install.py" \
  --install-dir "$NEW_PRIVATE_DIRECTORY" --pg-bin "$TRUSTED_POSTGRES_BIN" \
  --tag "$INDEPENDENTLY_READ_TAG" --commit "$INDEPENDENTLY_READ_COMMIT" \
  --magpie-port "$DEDICATED_MAGPIE_API_PORT" --magpie-web-port "$DEDICATED_MAGPIE_WEB_PORT" \
  --internal-url "$APPROVED_INTERNAL_PIVOT_URL" --update-key-file "$PRIVATE_INGRESS_KEY_FILE"
```

**仅测试实例**在命令上显式增加 `--source-channel test`，并把 `--tag`/`--commit` 指向同仓已发布的测试 prerelease。调用方给出的 tag/commit 必须与 channel 相符：`stable` 遇到 prerelease、`test` 遇到正式稳定版都会在安装前停止。

可选 `--proxy` 与 `--ca` 只用于部署方预备的无凭据 HTTPS 出口和 CA bundle：它们只传给 `git fetch` 与 npm 构建子进程，GitHub API/制品下载仍走直连 HTTPS，不继承调用方的凭据或其它环境。安装器按显式身份重新核验并下载归档，逐文件比对 Git blob，用 `source_update_stage._build()` 从该版本的锁定依赖构建前端，再在新目录独占创建 PostgreSQL 数据目录、SCRAM 口令、数据库 `pivot_<24 位实例 ID>` 与实例档案，并执行该检出内的 Alembic 迁移。最终把预绑定的 127.0.0.1 监听 fd 交给 `tools/source_service.py` 启动真实 Pivot。拒绝现有安装目录、被占用端口、错误频道或不完整制品。

- **首装即启用受管网页更新**：安装器只接受已校验的 `--internal-url`（`http(s)://<内网域名>/pivot2/`），并**精确派生**更新 origin 为 `scheme://netloc`（协议＋主机＋非默认端口，无路径、无尾斜杠、无查询或片段）。它读取独立的 `--update-key-file`（0600、32–128 字符、与 admin token 不同），把密钥复制到实例私有目录，并把 `--update-origin` 与 `--update-key-file` 传给 `tools/source_service.py` 的受管更新模式。因此第一次启动就是 `source_update_runtime.supervise` 的单监听受管服务，网页更新可用；**无需第二次启动**、无需单独更新服务器、无需新增 Pivot 账号。密钥内容不进命令行、日志、浏览器或仓库；`active.json` 只保存 `update_origin`、`update_key_file` 与 `update_key_sha256`（密钥字节的 SHA-256）。
- **可信入口的两条路由**：入口必须识别实例所有者，**丢弃客户端伪造的** `X-Pivot-Update-Key` 与 `X-Pivot-Owner-Session`，只给已授权的同源 `POST /pivot2/api/v1/user/source-update/prepare` 和 `POST /pivot2/api/v1/user/source-update/confirm` 注入这两项（后者为该会话稳定的非敏感 ID）；保留原始 Host 与 Origin。服务以 `proxy_headers=False` 启动，不信任客户端断言，也不向别的路由放密钥。入口认证与配置仍属部署方前置条件，见 `docs/source-web-update.md`。
- **origin/key 漂移拒绝**：`--resume` 不得再传 `--internal-url`、端口或 `--update-key-file`；它重新读取激活记录里的 URL 派生同一 origin、复核实例私有密钥文件的字节摘要，并用同一 origin 和同一密钥路径启动。URL、origin、密钥文件名、密钥内容或摘要任一漂移都在启动子进程前拒绝。`source_service.py` 在 `--resume-activated` 时还要求激活记录的 origin 与派生值一致、密钥文件名与启动参数一致、密钥摘要相符。
- **channel 绑定**：首装的 `--source-channel` 传给 `source_service.py`，在 fork 任何子进程前写成进程级 `PIVOT_SOURCE_CHANNEL`，写进实例的 `active.json` 与 `source-active.json` binding；`--resume` 复核该值后仍用同一频道重启。因此测试实例 U1 重启或热更新后仍只发现原仓测试 prerelease U2；默认正式实例只发现原仓正式稳定 Release。改 binding/激活记录中的频道会被拒绝。稳定/测试 channel 与上述更新入口、origin、key 的绑定互不替代。
- **可选 GitHub 只读凭据**（仅共享出口 IP 被匿名限流时需要）：部署方自备仅 `Frankly666/pivot-agent-console` 只读的细粒度 token 文件（例如 `/srv/pivot-acceptance/secrets/github-release-read.token`），首装显式传 `--github-read-credential-file "$PRIVATE_GITHUB_READ_TOKEN_FILE"`。文件必须是当前非 root 实例用户拥有的普通文件、非符号链接、0600、无组/其他权限位、有界大小且是合规 token 形状，父目录同样为受信私有目录；缺失或无效会**明确停止首装**，不会静默退回匿名读取。安装器只把该私有文件复制到实例目录 `instance-<id>/github-release-read.token`（0600），`active.json` 只记 `github_read_credential` 布尔值；`--resume` 不再接受该参数，只复核并使用同一实例私有文件。**轮换**：部署方原地替换该 0600 文件的字节（同一属主、形状与权限），每次发现轮询都重新读取，因此无需改记录、命令行或重启换路径；文件变成不可读/无效时更新检查转为「暂时无法检查」／`state: unavailable`，不会崩溃或绕过鉴权。token 字节与 `Authorization: Bearer` 头只出现在主机**精确等于** `api.github.com` 的请求上；不进 github.com、资产 CDN、npm、浏览器、用户 API、日志、profile、active/source-active 记录、构建产物、子进程命令行或其它主机。不配置时默认匿名访问，与现在完全一致，普通使用绝不要求 token。
- `local-ready` 输出说明本机 API 与已构建前端文件已实际响应，托管进程仍在运行；`local_port` 供已授权的内网入口连接，`internal_url` 初始仍是待验证地址。AI 必须独立从该地址检查页面和 API 后才能报告内网可用；不能验证就明确写「内网入口未验证」，不能把 localhost 当最终链接。
- 在已授权的进程托管方式中保持安装器运行；退出会关闭它自己的 Web 与 PostgreSQL 子进程，并保留新目录供恢复或诊断。只需重启原实例时，用 `--install-dir`、`--pg-bin`、`--tag`、`--commit`（同一 `--source-channel`）加 `--resume`：它复核激活记录里的显式身份、频道、更新 origin/密钥绑定、档案、数据库簇标识和原端口，不重新下载或迁移。
- 服务启动后 `tools/source_release_monitor.py` 每 300 秒按绑定频道读取原仓：`stable` 只读 `/releases/latest`，`test` 只读同仓 `/releases?per_page=100` 中的 prerelease 候选并精确复核。仓库/tag/commit 身份核验不等于密码学签名，网页更新还需 `docs/source-web-update.md` 所述的可信所有者入口与确认流程。
- Magpie 的模型供应商授权由用户在自己的浏览器完成，不读取旧网关凭据。系统服务注册、生产签发和网页热切换不在首装范围内。

## 校验边界

安装器能证明：GitHub 上原仓身份与 Release 状态、annotated tag 精确指向传入 commit、归档每个文件与该 commit 的 Git blob 一致、归档字节与 GitHub 报告的长度/摘要一致、前端由同版锁定依赖构建、本机 API/前端实际响应。它**不**证明：调用方独立读取 tag/commit 的过程、线上正式发布策略、真实内网入口、授权模型供应商或浏览器中的网页更新确认。精确 tag + commit 由用户/调用方给出并独立核对，是本方案唯一的外部信任锚。

## 隔离测试

```bash
python -m pytest tests/test_stable_source.py tests/test_stable_first_install.py \
  tests/test_source_release_monitor.py -q
PIVOT_STABLE_INSTALL_E2E=1 python -m pytest tests/test_stable_install_e2e.py -q
```

测试用本地临时 Git 仓、显式 tag/commit 的 fixture 归档与模拟 GitHub API 响应，覆盖显式来源参数与形状校验、stable/test 状态互不混入、channel 贯穿首装/激活记录/重启、无自指 pin 文件、draft/prerelease/可变/错 tag/错 commit、制品元数据与字节不符、归档与 Git blob 不符、入口结构与端口校验。另覆盖更新 origin 的精确派生、私有密钥形状/权限、首装带 `--update-origin`/`--update-key-file` 启动、`--resume` 保留同一入口与密钥、URL/origin/文件名/密钥内容/摘要漂移被拒绝、channel 绑定；前端 `ExecutorsPane.tsx` 按正确大小写显式导入 `./ExecutorCatalog.tsx`，由 `npm run build` 与 `tests/executors-pane.test.ts` 复核。E2E 另用真实 PostgreSQL、迁移与真实 Pivot 服务验证 `local-ready`；仅 GitHub 读取、npm 构建和非 Linux 主机的 OS 身份检查被 fixture 替代。
