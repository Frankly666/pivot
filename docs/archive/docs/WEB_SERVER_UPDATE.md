# Pivot 内网工作台：服务器网页更新

这是服务器更新，不是浏览器安装包。用户始终访问原地址，数据与身份留在原实例。正式启用前必须完成一次管理员接入，并独立验收两个真实编译版本、同一入口、原数据库。旧安装没有控制面，不能直接点按钮迁移。

## 用户看到什么

1. 服务器从已批准的固定来源低频发现新版本，不自动下载或执行。
2. 左侧底部「更新」展示版本变化和签名说明。数据库、Worker 协议或用户插件不兼容时，显示原因和不可点击的「不能更新」。未知兼容性也不放行。
3. 主人点击「更新并重启」才拉取。下载显示签名总长度中的实收进度；验证、排空、重启只显示阶段。服务切换前可取消。控制器中断后，旧服务仍只能完成在途工作不等于恢复：必须确认同一旧实例、进程和构建已重新接活，才可报回退完成。
4. 新连接仍请求原地址，页面检查实际编译构建与服务器版本。只在能证明新版本没有获得写权限时恢复旧版本；开放写入后若不确定，不擅自回退。

排空期间不再领取新主脑回合、Worker 作业、反馈、摘要或定时派活，但保留待领队列；已有回合、反馈和 Worker 租约可续租或提交，超时不杀任务。原进程未完成的可重建摘要不能算业务已交付。正式更新不迁移、复制或重建数据库、插件、附件、配置和 Magpie 身份；由原实例续用。

## 首次管理员接入

需先发布并独立验收含更新功能的服务器 U1，原 d47 已装实例没有这套网页控制面。管理员准备并钉住更新源、相应的独立验证器和信任根（旧模式为发行公钥）、批准的运行基础摘要、真实 U1 槽和版本状态。运行基础包括既有服务启动代码、控制器、Python、依赖、Worker、数据库迁移及原内置插件；它独立受保护，网页更新不能改写。管理员不得给 Web 进程系统启动权，也不得给控制器任意命令或其他服务权限。

控制器、应用、已批准入口使用不同 UID。只允许控制器查询、启动、停止 pivot2-v1.service。配置由根拥有并经独立 SHA-256 钉住；旧有 v1 固定内网 HTTPS 源的 JSON 字段为 v、installation、app_base、release_root、controller_uid、app_uid、sharing_gid、public_origin、stable_origin、raw_key、base_digest、ca_file、db_description。raw_key 为 32 字节 Ed25519 公钥小写 hex；数据库描述仅控制器可读，绑定原实例本地数据目录。release_root 与 releases 为 0710，controller 为 0700，rpc 为 0750；同文件系统，应用只能组读受信槽、入场记录和窄 RPC。

受审启动保护对该实例的 start 和 ready 都追加同一项 --web-update <管理员批准路径> <独立摘要>；不改 installation.json。同一已审核的更新控制器副本运行 deploy/release_service.py --profile <管理员批准路径> --profile-sha256 <独立摘要>。先核对初始槽、state.json、current、lock、入场记录、独立 UID 与 systemd 权限，再开放网页按钮；目前未完成现场接入验收。此页不是未经审核可直接在生产机执行的安装指令。

### 新装只选原仓 GitHub 原生模式（v3）

只信任批准的验证器和公开信任根，**不要求用户维护签发私钥、配置 Token 或另建发布地址**。每次只允许一个控制器、一份固定模式的配置。新装不使用旧版 Ed25519 清单或 `release-channel`；旧模式也不会自动迁移或降级。

控制器就绪后启动即检查，此后默认每轮结束等待 300 秒。优先查询原仓 `/releases/latest`；需要公开、不可变、非预发布的稳定发行以及四份指定资产，只有标签不算。新版本首次发现、主人点确认执行时核验固定仓库 ID、标签、提交、树、附件、Actions 证明及兼容性。元数据未变时仅刷新状态，不下载更新体。遇到网络故障或限流则未确认，遵守退避，不改找其他分支或安装旧版。没有“立即必达”的保证。

同一主人确认后才下载已绑定摘要和长度的更新文件，核实停止接单、原版排空、切到新槽；新进程仍处于禁写时再查当前发行。若此时撤版、身份变化或失联则恢复原版；一旦已持久化即将放开写入的决定，恢复只依据本机写权和新进程健康，不再因为外网状态切回旧版。正式发布证明不设旧模式 30 天窗口，仍要严格递增序列、校验真实时钟、复核授权，不得使用缓存绕过撤版。

### 首次受控槽

这一步由正式 `--github-stable` 首装自动完成一次，也适用于 [正式同仓首装](../packaging/install/AGENT-INSTALL.md#正式同仓首装linux-x86_64)。U1 是本次首装的版本，不得以另一个 build 冒充。安装器先保持入口关闭，以专用应用账号完成首次启动，确认数据库版本为 `0003`、`state/first-start` 已消失且私有探针就绪，然后停止原单元。彻底停止后才初始化槽。**控制器不穿透应用 0700 目录读取管理员数据库口令**，只创建独立的只读角色和描述文件。

- 应用、控制器、内网入口为三个独立非 root UID。控制器需要一个独立、管理员已审、不可由应用改写的同版代码树（含 `install/pivot.py`、`deploy/`、`pivot_release_update/`、`pivot_cloud/` 及依赖）。其引导器字节需与 U1 清单相同。控制器另有访问原主人套接字所需的最小组权限；应用可读控制器的槽和窄 RPC，入口账号不得写入这些目录。
- `release_root` 指向控制器独占、所属组为 `sharing_gid` 的新空目录（0710），与应用根不嵌套。控制器专属 0600 的 `db_description` 位于**另外**的受保护目录；仅包含本机只读 `dsn` 和绑定的 `data_directory`（原应用根下 `state/postgres`）。只授予检查 `SHOW data_directory`、`alembic_version` 及排空/状态所需的最低访问权限，绝不复制数据库管理员密钥。
- 管理员核实首装实际版本、来源、引导器、验证器及信任根、运行基础、内网入口 UID 和数据库状态。复制 U1 的 `installation.json`、`runtime.seal`、`manifest.json`、`pivot-release.json`、`pivot-release.jsonl` 至独立的 root 管理证据目录，不含私钥、账号、数据库或状态目录。由管理员另行审核的 `approval.json` 也放在此处，且仅含以下字段：`v`（整数 1）、`instance`（从本次 `state/instance` 核实的 32 位小写十六进制）、`schema`（字符串 `0003`）、`worker_protocol`（批准的实际正整数）、`profile_sha256`、`manifest_sha256`、`runtime_sha256`（分别对应批准的 profile、首装 manifest 和 runtime.seal 原始字节）。仅控制器可读所需证据；文件与父目录均为 root 所有、无链接，组和其他人不可写；批准记录和配置的 SHA-256 必须独立取得，不让本机文件自证。资料不得入库。

先在受审的同版控制器代码目录准备 `host.json`。只填九项本机事实：`installation`、`app_base`、`release_root`、`controller_uid`、`app_uid`、`sharing_gid`、`public_origin`、`base_digest`、`db_description`。后者只填路径；运行基础摘要是首装清单 files 剔除六个可换根、frontend/dist、packaging/install 后的规范 JSON SHA-256，须与已核验索引的 foundation 及实际运行基础逐项相符。独立保护的解释器、服务账号权限和配置还要另验，不能只比两个声明的字符串。

```sh
"$APPROVED_PYTHON" -I -B deploy/prepare_github_update_profile.py \
  --host "$HOST_JSON" --github-immutable --gh "$TRUSTED_GH" --gh-sha256 "$GH_PIN" \
  --trusted-root "$SIGSTORE_ROOT" --trusted-root-sha256 "$ROOT_PIN" --output "$NEW_DRAFT"
```

输出是操作者 0700 目录里的新 0600 草稿，模式固定为 `v=3`、`source=github-immutable-v1`。独立核准后将相同字节放到无链接、应用和控制器可读但不可写的 root 管理路径，绑定摘要并完成上述批准记录。控制器与应用须可遍历对方要求的父路径，不开放应用私有根或数据库。以控制器专用账号执行：

```sh
"$APPROVED_PYTHON" -I -B deploy/initialize_github_update.py \
  --profile "$APPROVED_PROFILE" --profile-sha256 "$PROFILE_SHA256" \
  --receipt "$APPROVED_RECEIPT_DIR" --approval-sha256 "$APPROVAL_SHA256" --check
```

`--check` 会取同仓当前不可变正式版索引、Actions 证明和对应热更附件，验证后丢弃临时槽。只有同一 U1、相同协议/基础、六个可更新 Python 根与前端逐文件一致才通过。确认仍有授权且保持停机，原命令去掉 `--check`；它只建立槽、状态、锁、`current` 及最后的准入记录，并在 `release_root/controller/pivot2-v1.service` 留下待审草稿，不安装单元、不启动、不改原服务。若失败，切勿复用部分写入的目录，隔离后重新审核；未接管且确认未有其他写入者时继续使用已核准的原 U1 单元。

管理员核对草稿与原单元，除 start、ready 使用同一 `--web-update` 和已批准 profile 摘要外不应有行为改变。审核后由管理员受控登记该单元并启动，同时让独立控制器常驻运行上文 `deploy/release_service.py`。确认现有数据库、用户配置、插件、原地址与 owner 身份、健康检查和真实 U1 编译标识；再按文末验收两版切换。中途只有在证明新版本没有写入资格时才可退回原版本；不能证明就暂停写入、保留证据。没有真实权限、已审材料或可用环境时，报未验证，不要直接开放入口。


### 旧 v2 同仓模式：仅保留既有管理员接入

**普通使用者不填更新地址、Token 或公钥。** 这里的 HTTP 是已有的、仅本人可用的受保护内网入口；读取发行清单和下载版本时，控制器另走 HTTPS。没有经过审核的 U1 基础、正式发行公钥和独立摘要时，不能开启此模式；从 Web、更新包或同一个未验证的下载地址取得钥匙都不算接入。

1. 管理员先独立核实 U1 的引导器、控制器、依赖、原实例身份及运行基础摘要，检查受控三方 UID、数据库只读描述文件、权限与初始槽。控制器必须来自独立保护的基础，不能从应用可写目录执行。初始槽、运行基础和系统单元不是下列工具生成的。
2. 由首次安装的受审材料提供一个规范的 Ed25519 公钥（SubjectPublicKeyInfo PEM、LF、末尾单个换行），从独立可信记录获得**整份 PEM 文件**的 SHA-256，并核实解出的原始公钥与发行记录中的 `release_public_key` 完全相同，不是审核签名钥。不能使用示例、临时或由当前下载提供的指纹；轮换须另做受信基础接入。
3. 在已准备好目录、只使用受审 Python 3.12（含 FastAPI 与 updater 依赖 cryptography≥44）和源码的目标主机，以普通管理员身份准备 `host.json`。只含上面 v1 的九项本机事实：`installation`、`app_base`、`release_root`、`controller_uid`、`app_uid`、`sharing_gid`、`public_origin`、`base_digest`、`db_description`。只写描述文件路径，不要复制连接串、口令或令牌。运行下列**离线草稿工具**；输出路径必须是自己 0700 目录里的全新绝对路径。

```sh
"$APPROVED_PYTHON" -I -B deploy/prepare_github_update_profile.py \
  --host "$HOST_JSON" --public-key "$APPROVED_PUBLIC_PEM" \
  --public-key-sha256 "$INDEPENDENT_PEM_SHA256" --output "$NEW_DRAFT"
```

4. 草稿为 0600，固定 `v=2`、`source=github-official-v1` 与受信公钥。没有自定义仓库、分支、镜像、代理、CA 或令牌选项。命令只打印**草稿** SHA-256，不能拿它直接为自己背书。独立审核后由有权限的管理员把核准的同一份字节放入 root 管理目录，保证文件及父路径不能被组或其他人写入、没有链接、应用与控制器均可读，再将独立核定的配置摘要分别绑定给上述 start、ready 和控制器。不得将工作台入口、用户资料或本机草稿提交至仓库。
5. 旧 v1 主机继续使用原受审 HTTPS 源；不会自动迁移，也不在断网或验证错误时改找另一个源。切换前先做好双版本同址演练。升级清单不能更换控制器、信任根、系统服务单元或首次接入方式。

### 仅旧 v2：从发布到发现

- 签名上游固定为 `Frankly666/pivot-agent-console`。控制器启动后检查一次，随后默认每轮结束等 300 秒。就绪条件不满足时不取清单，更新进行中不并行检查。页面查询的是本实例的状态，不是每个浏览器去请求 GitHub。
- 只读 `release-channel` 分支 `stable/feed.json` 的单次快照。它承载签名清单、签名及由清单摘要绑定的兼容性、运行基础和中文说明。打标签、提交源码、创建 Release 本身都不会触发安装。先在保护的发布流程中独立验收，再核实已发布的精确版本和资产，最后才晋升签名快照。
- 点击确认后会重新读取并复核同一版证据；实际下载的是该仓 `vX.Y.Z` 版本下的 `<SHA-256>.tar`，不走 latest 或任意直链。只允许资产下载阶段一次特定 GitHub CDN 跳转，仍需核对签名中的长度、归档和文件摘要。正式 CDN 样本、真实权限与限流行为需要现场复查；不匹配则停止，不临时放宽来源。
- 缓存不会延长签名有效期。限流、断网和缓存延迟意味着本机未必立刻发现新版本；不能把「暂时无法检查」写成「已是最新版」。不能用旧签名指令降级，已知不可逆或证据不足的更新不允许用户强行确认。

## 发布合同

旧 v1/v2 保留 stable Ed25519 合同和短有效期；新 v3 使用上述 GitHub 原生证明。都要求严格递增的 sequence、linux/amd64。首次安装 private-rc 不属于此合同。用同一 Git 树构建前端，其 VITE_PIVOT_BUILD_ID 固定为完整 40 位 Git SHA，版本必须与签名、实际后端及真实前端匹配。

- 旧 v1 HTTPS 源提供 /stable/manifest.json、/stable/manifest.sig 与 /artifacts/<SHA-256>.tar；不跟跳转、不回退任意分支。稳定清单只经明确发布门禁晋升。
- 包只允许六个完整 Python 根（pivot_app、pivot_ai、pivot_ledger、pivot_loop、pivot_tools、pivot_im）和完整 frontend/dist。根必有 __init__.py，更新禁止附 plugins/、运行时和用户数据。
- pivot_app/release_compat.json 包含目标构建及支持的插件 API、执行器、渲染器、内置插件。pivot_app/release_base.json 只含规范 JSON 字段 v=1、base_sha256。两者在 files 签名表内，旧 v1 源另放字节一致的 /compat/<SHA-256>.json。
- pivot_app/release_notes.json 含 v=1、build_id、version、locale=zh-CN、features、improvements、fixes 三份纯文本列表，在 files 表和旧 v1 源 /notes/<SHA-256>.json 使用同一字节；不接外部 Release 正文或 HTML。更新证据变化后须重新确认。
- 当前网页更新只允许 schema、Worker 协议不变，且每份历史插件引用要能从原只读插件目录重新生成相同 SHA。缓存中独有、文件变化、祖先/成员链接或无法验证的归档都在停止原服务前阻止升级，运行中的健康不受影响。迁移和不可逆破坏须另行审定；不能用网页确认绕过。打标签、签发、发布与用户确认是四个动作。
- 只有完整签名 Python 包和已选版本的 Web 构建来自新槽；主脑提示词、插件、身份与私有数据仍读已批准的原目录，不以旧 dist 兜底。HTML 真实引用的入口脚本需要签名摘要，实际执行入口后才写入页面 build 标记；未加载的旁支文件不能代替。受审运行基础摘要必须在 U1 实机独立绑定真正的不可变解释器、依赖、Worker、启动与迁移，不以比对两个声明摘要冒充。

## 验收

合成适配器、签名和控制器测试不能替代实际核验。必须独立证明两版真实前后端进程在同 URL 切换、同一数据库持久化与写入排他、正常断线重连、候选错误时原版恢复、插件与历史材料保留；不能用旧前端或假进程证明。控制器被强制停止时的 RPC 残留套接字恢复尚未验收，不承诺页面自动重连。生产等价入口、systemd、实际数据库或真实双版本编译不可用时，分别标未验证，不宣称可上线。
