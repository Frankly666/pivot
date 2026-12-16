# 维护者说明：准备一个未启用的版本

这是首装和网页更新共用的**下载与验签步骤**。它不替代首装，不会启动或切换服务，也不会修改数据库、配置和现有版本。不要把下列维护命令作为另一套用户安装方式。

在 Linux x86_64、Python 3.11 或 3.12 上，使用项目的 `release` 可选依赖。从可信检出目录调用：

```bash
python -m tools.stage_release --root "$PRIVATE_STAGE" --public-key "$PINNED_RELEASE_KEY_HEX"
```

- 目录由当前用户拥有，权限为 0700，路径不能有符号链接。公钥是独立固定的、只用于 Pivot 稳定频道的 Ed25519 验签公钥（64 位小写十六进制），不能来自这次下载。不要传入私钥或令牌。
- 更新已有实例时，调用方必须同时提供来自可信本机记录的 `--current-version`（不含 v）、`--current-sequence` 和 `--current-build-id`（40 位提交 SHA）。缺项、回退或身份冲突会报错。三项相同只表示本机记录与频道一致，不证明本机文件完好。
- 只读原仓 `release-channel` 分支的 `stable/feed.json`。验签通过后按签名中的版本查原仓精确 Release，核对不可变状态、制品长度和摘要，自动下载 `<sha256>.tar`。只接受清单内的普通 USTAR 文件，不保留执行权限。找不到频道、发行版或信任材料时停止，不回退到源码分支或第三方地址。
- 标准输出为 JSON。`current` 无需下载；`staged` 给出全新目录，包含 `feed.json` 和 `payload/`。Python 调用方可向 `stage` 传入 `progress(received, total)` 获取真实字节数。传输完成不代表验收通过。
- 仅在验签和逐文件校验完成后，才将隐藏目录原子改名为 `inactive-*`。这不是断电持久性承诺。不得激活遗留的 `.staging-*`；即使是完整目录，启用前也要重新核验签名、构建、运行基础与兼容性，单独完成变更确认、服务切换及健康检查。

隔离测试：`python -m unittest discover -s tests -p 'test_*release*.py'`。测试使用临时生成的 Ed25519 密钥和模拟 HTTP 响应，不证明正式签发、在线下载和网页更新已完成。

## 服务端检查更新

受信启动器在**已完成激活**后，用独立固定的发行公钥和本机已激活记录构造 `tools.release_monitor.ReleaseMonitor(active_directory=..., public_key=..., feed_sha256=..., build_id=...)`，传给 `create_app(release_monitor=...)`。其中公钥为 32 字节；目录、回执摘要及提交来自已激活版本，不能把新下载的 `staged` 输出直接当作激活记录。检查器和验签工具由独立受信的基础环境提供，不从更新包、网页输入或当前工作目录查找。默认启动不启用外联。

Web 进程在启动时检查一次，每次检查完成后等 300 秒再查。每个服务进程至多一个检查线程；单实例使用单 Web 进程，避免重复请求。仅核验签名和新版本对应的仓库、Release 与制品元数据，不会下载或热切换。关闭服务时停止后续轮询，正在进行的只读请求可以在超时前结束，不再写缓存。

`GET /api/v1/user/release-status` 只读本机缓存。未配置或运行版本身份不符返回 `disabled`；初次检查中为 `checking`；`current` 和 `available` 附带频道版本；请求失败、签名异常、数据过期或版本回退返回 `unavailable`。可发现不表示已获准升级。安装控制器、网页按钮、生产签发和服务切换仍需独立接入与验证。

## 已选制品的离线验证与首启

在可信基础环境中使用独立固定的公钥、签名清单回执摘要和基础环境摘要：

```bash
/opt/pivot/foundation-venv/bin/python -I -B /opt/pivot/foundation/tools/launch_managed_web.py \
  --selected "$STAGED_DIRECTORY" --public-key "$PINNED_RELEASE_KEY_HEX" \
  --feed-sha256 "$SELECTED_FEED_SHA256" --base-sha256 "$PROVISIONED_BASE_SHA256"
```

默认只做离线验证：重新验签、核对回执和有效期，重新计算每个文件的 SHA-256，并拒绝任何额外文件或链接。输出 `verified` 只表示选中的文件与签名、运行基础身份匹配，未安装或启动服务。基础环境 SHA 由可信部署方证明；启动器不会自行证明 venv 中所有依赖的来源。

首次启动时，安装控制器另传 `--serve-profile` 指向独立运行目录 `instance-<24 位十六进制实例 ID>` 下的 0600 `web.json`。其中 `profile` 固定为首装时该档案的绝对路径，不能移动或复制后用来启动；`http_port`、`db_port`、`magpie_port`、`magpie_web_port` 是不重复、非保留的本机端口；`db_password`、`admin_token` 是分别独立生成的 48–128 位小写十六进制。控制器先在专用 PostgreSQL 上建立并迁移与用户名相同的新数据库 `pivot_<实例 ID>`，并负责网关和官方 Magpie 反代。不要使用已有实例的数据、口令或端口。启动器不会读取现有环境中默认的数据库、插件目录或端口。启动后应用只正常写入新实例的数据库和数据目录。

以非 root 实例所有者运行。启动器先占用选定的 127.0.0.1 端口，成功才从已完整核验的目录加载应用及原有 Web 静态文件，请使用现有受控内网入口访问 `/pivot2/`。只有实际启动才启用读取签名频道；默认验证没有网络。此前已激活但没有 `profile` 字段的档案，只能由控制器在核对原激活记录中的绝对位置和原档案摘要后原样使用，不重写或放宽普通首次启动检查。此命令不是用户的第二种首装方式，不创建系统服务、生产签名或正式 Release，不切换或回退已经运行的服务。生产安装脚本接入仍需另行完成。

## AI 首装调用

这一步由执行 README 安装提示词的 AI 处理。前置条件是同仓正式签发的稳定频道、经独立验证的同版本基础环境（可信源码、Python 依赖、迁移文件、公钥与基础摘要），以及由用户已授权的现有内网入口、单独的本机 Magpie 推理和 Web 地址。没有正式版本或信任材料就停，不要求用户手动下载文件，也不用旧包或分支绕过。

可信基础环境内的调用形态：

```bash
"$FOUNDATION_VENV/bin/python" -I -B "$FOUNDATION/tools/first_install.py" \
  --install-dir "$NEW_PRIVATE_DIRECTORY" --pg-bin "$TRUSTED_POSTGRES_BIN" \
  --public-key "$PINNED_RELEASE_KEY_HEX" --base-sha256 "$PROVISIONED_BASE_SHA256" \
  --magpie-port "$DEDICATED_MAGPIE_API_PORT" --magpie-web-port "$DEDICATED_MAGPIE_WEB_PORT" \
  --internal-url "$APPROVED_INTERNAL_PIVOT_URL"
```

- 自动获取、重新验签并选中完整制品。安装器在新目录独占创建 PostgreSQL、SCRAM 口令、数据库和实例档案，再执行基础环境内的迁移并用可信启动器启动。拒绝现有安装目录或不完整制品；不安装系统依赖、不修改现有 Nginx、生产服务或用户数据。
- `local-ready` 说明托管进程仍在运行，且本机 API 和已签名前端文件已实际响应；输出的 `local_port` 供已授权的内网入口连接，`internal_url` 初始仍是待验证地址。AI 独立从该地址检查页面和 API 后才能报告内网可用。不能验证就说明，不能改报 localhost。
- 在已授权的进程托管方式中保持安装器运行；退出会关闭它自己的 Web 与 PostgreSQL 子进程，并保留该新目录供恢复或诊断。首启通过真实本机检查后才以 0600 原子保存激活记录。只需重新启动原实例时，用同一可信 CLI 的维护模式：保留 `--install-dir`、`--pg-bin`、`--public-key`、`--base-sha256` 并加 `--resume`，不要传初装的端口与 URL 选项。它复核之前选中的签名制品、档案、数据库身份和端口，仍提供原路径，不重新下载、初始化或迁移；若端口已被用或档案改变就停止。过期的发行清单只可启动完全匹配的已激活版本，不可用来安装其他版本或屏蔽远端发现的时效要求。系统服务注册和网页热切换仍需另行接入。Magpie 由用户在自己的浏览器完成供应商授权，不读取旧网关的凭据。
