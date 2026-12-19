# Pivot V1 首装 · 安装代理技术契约

本页供执行安装的 AI 和维护者使用。用户入口见[首次部署](README.md)。

## 执行原则

- 目标主机、批准域名/入口和执行授权齐全时，直接按本文自动完成预检、依赖补齐、安装、服务启动和更新接入；不要把能自行核验或由安装器自动补齐的事项反问用户。只有缺少授权、缺少必须由用户选择的批准入口，或必须由用户本人完成的授权（如 Magpie、Worker）时才询问。
- 交付网址前必须实际验证电脑和手机能打开真实工作台、未认证请求被拒绝，并核对页面版本与入口；未实测就说明停点和未验证项，不能把“已配置”“已启动”写成浏览器可用。
- 重跑或复检不得覆盖已有安装、配置、数据库、插件或用户数据。目标目录、服务或更新槽已存在时停在原实例上核对，按已验证的更新流程处理，不在原目录重跑首装。
- 首期只做稳 Linux x86_64 + 真实 systemd。没有 systemd 的主机、Worker 底座升级和跨版本数据库迁移不在首装范围；遇到时明确报告不支持或需另行走专门流程。

这是独立的首次安装链，不是 `install.sh`，也不是旧版仅本机的 `deploy/preview.py`。本版不开放公网。V1 用户走专用 `intranet-http`，旧 `cloud` 模式仍指 HTTPS。签名制品、目标授权或验证记录缺失时，不能假定已发布或可访问。当前候选只接受明确授权、符合校验的完整 DNS 域名；`.internal`、`.local` 等特殊后缀仍会被拒绝。不要自行改校验、改域名或把它们替换为 IP。

## 可选：识别本机的 DevCloud 域名

如果用户已填写域名，跳过此步骤，不覆盖。否则读取同一已验证安装制品或同一受信发行版本的 [Knot 域名助手清单](knot-devcloud-domain.json)。它是项目附带的调用入口，不是 Skill 本体；不需要把 Skill 复制到仓库或绑进启动服务。

只有用户明确同意使用域名助手，并已授权操作目标 DevCloud 部署机时，才从公司批准的 Knot Market 流程核对清单里的 Skill ID、版本和官方元数据 `file_hash`。该值只固定市场元数据，不能作为已安装文件摘要或源码授权。若还未安装，需要另经用户批准走官方安装入口；无法从批准来源确认实际安装来历、版本或执行权限时，停止尝试该助手。没有可信公司工具、Bash 4+ 或目标机所需的已授权身份环境时，也直接转手填；不要代填身份变量，不收集凭据。

获准后只在**同一台授权部署机**运行经官方流程验证的助手，只看它给出的本机域名候选。没有候选、只有 IP、域名歧义、来源不明，或与用户授权范围不匹配时，保留原有输入并让用户手填获准的 FQDN。单一结果也只是预填建议，先让用户确认。不要从外部电脑找同事机器、扫描网络、替代理登记 DNS、修改 Nginx、申请证书、开放公网或保存、回传原始技能输出及身份变量。候选不是证书、代理路由、网络访问或发布授权的证据；后续仍须走独立的企业 TLS/Host 和两端可达验证。本文没有宣称实际安装或调用了该 Skill。

## V1 内网 HTTP：固定源快照，不给浏览器打包

只支持公司已批准、端到目标主机加密保护、仅实例主人可进入的接入；普通办公网、裸 HTTP、通过未验证代理头传身份均不符合条件。入口负责人核验公司已有的主人认证和连接隔离。此分支使用 Pivot 应用层主人确认、访问密码与配对，接入端须双向透传 Cookie 和 Set-Cookie，不配置浏览器 Basic 挑战。应用只经私有 UNIX 套接字接收经操作系统核实的专用本机接入 UID；不是普通共用代理 UID、root 或应用 UID。不能仅靠网络地址、配置文件中一条标记或服务监听宣布可用。

### 正式同仓首装（Linux x86_64）

从原仓不可变正式版复制整段命令，替换最后一行的入口地址。安装命令会先核对该提交的引导器 SHA-256，再通过 `--github-stable` 校验 Latest、标签、提交、树、四件附件和 Actions 证明。需要自定义目录时修改 `--root /srv/pivot`。只在空机执行。

通常无需准备验证器。安装器自动下载固定 GitHub CLI 和 Sigstore 信任根。离线准备的管理员可同时指定 `--gh`、`--gh-sha256`、`--trusted-root` 和 `--trusted-root-sha256`，摘要针对解压后的可执行文件和根文件。文件须由 root 管理，不允许链接或组和其他用户有写权限。

### GitHub 读取权限

- 维护者使用当前 github.com 的 gh 登录态。CI 使用工作流授权。部署和更新仅需读取原仓公开内容，可选用主机专用的只读身份。禁止把发布凭据或个人 gh 配置复制到实例。
- 共享出口建议在首装前用主机的凭据管理工具将只读令牌写入 `/etc/pivot2-github.token`，单行、root:root、0600。安装器和初始化进程使用该身份，systemd 通过 `LoadCredential` 仅交给 `pivot2-v1-updater.service`。轮换后重启该服务。应用、浏览器和下载 CDN 不接收该令牌。未配置时公开读取，认证错误会停止，不自动改用匿名额度。
- 首装后才添加凭据，可用 `sudo systemctl edit pivot2-v1-updater.service` 添加 `[Service]` 下的 `LoadCredential=pivot-github:/etc/pivot2-github.token`。旧控制器只识别环境变量时，改用 `EnvironmentFile=/etc/pivot2-updater.env`，由 root 在此 0600 文件中写入一行 `GH_TOKEN=主机专用只读令牌`。执行 `sudo systemctl daemon-reload` 和 `sudo systemctl restart pivot2-v1-updater.service`。不要在命令行、日志或应用配置中填写令牌。已安装的控制器不会随网页更新替换。
- 命令环境中的 `GH_TOKEN` 或 `GITHUB_TOKEN` 只对当前进程有效，不会自动转交给更新账号。若 GitHub 限流，按提示的 UTC 时间重试，或配置该主机的只读凭据。

### 已装实例的一次性权限修复

旧版生成的 Polkit 规则引用 `subject.uid`。在 Ubuntu 24.04 上即使控制器运行正常，更新时也可能无法重启服务。在已运行且空闲的旧实例上，管理员可用以下命令检查权限。对已处于 active 状态的服务执行 start 不会重启进程。

```sh
systemctl is-active --quiet pivot2-v1.service &&
  sudo -u pivot2-updater systemctl --no-ask-password start pivot2-v1.service
```

仅当返回需要交互认证，且文件是 Pivot 生成的原始规则时，执行一次修复。保留原有精确单元和启停限制，Polkit 会自动重新加载。再次执行上面的检查，成功后再点网页更新。

```sh
rule=/etc/polkit-1/rules.d/50-pivot2-v1-updater.rules
uid=$(id -u pivot2-updater) &&
  sudo sed -i "s/subject.uid === $uid /subject.user === \"pivot2-updater\" /" "$rule"
```

若之前已有更新进入切换阶段并回滚，控制器可能已记录该序号。此时等待序号更高的正式版，不要改写状态文件。新版首装已通过更新账号实际启动受控服务，无需重复修复。

#### Magpie 插件缓存

v0.1.36 起，新装的受控服务把 Bun 下载缓存放在独立临时文件系统中，插件、账号和数据继续持久化。此前 Bun 会把缓存与插件文件硬链接，重启时触发数据目录的链接检查。网页升级不替换主机服务单元。

旧实例先备份。若已有插件缓存，在空闲维护窗口停止应用，检查 `state/home/.config/magpie` 下的链接。仅当链接来自 Bun 下载缓存时，将 `runtimes/bun/install-cache` 单独归档到实例外，移除原缓存并检查插件文件的硬链接数已回到 1。仅移动目录到同一文件系统不会断开硬链接。不要删除 `plugins`、登录信息或数据库。其他来源的链接需先人工核对。

旧实例可按下列方式隔离缓存。将根目录改为实际安装路径。若已设置同一挂载则无需重复。完成后启动服务并检查就绪，再从网页更新。

```sh
set -eu
base=/srv/pivot
cache="$base/state/home/.config/magpie/runtimes/bun/install-cache"
sudo -u pivot2 mkdir -p "$cache"
dir=/etc/systemd/system/pivot2-v1.service.d
sudo mkdir -p "$dir"
printf '[Service]\nTemporaryFileSystem=%s:rw,nosuid,nodev,mode=0700,uid=%s,gid=%s\n' \
  "$cache" "$(id -u pivot2)" "$(id -g pivot2)" | sudo tee "$dir/bun-cache.conf" >/dev/null
sudo systemctl daemon-reload
sudo systemctl restart pivot2-v1.service
```

### 可选配置和检查

仅当入口负责人批准同源嵌入本实例官方工作台时，追加 `--native-magpie-path /magpie/`。只允许 `intranet-http` 且只接受这一精确值。选项写入 `installation.json`，Pivot 注入 `pivot-native-magpie` 并允许 `frame-src 'self'`。必须将整个域名交给 Pivot 私有套接字，包括 `/magpie/`。应用先校验主人会话，再由服务器与本机官方管理端建立会话。禁止在代理层另开 Magpie 转发或直通登录。未配置时保持 `frame-src 'none'`，管理入口关闭。

仅当主人已单独确认私有 GitHub 反馈仓库时，首装命令才追加 `--feedback-repository OWNER/REPO`。该值必须是 GitHub owner/repo 语法，且仅在非空时启用；未提供时保持默认不发布。安装器将它写入受保护的 `installation.json`，正式服务读取后接入 `AppSettings.feedback_repository` 和 `feedback_publish`，普通网页热更新保留该配置，不改更新基础、数据库或恢复规则。固定 `gh` 已由安装器准备并优先使用；管理员只需确保 `pivot2` 使用该工具在受保护 `HOME`/状态环境中完成服务账号的 `gh` 登录态授权，不复用 root 配置、不传令牌，也不把令牌写入明文配置。

正式安装已包含检查。只想提前看主机条件时追加 `--check-host`，只验证发行证明、快照及依赖锁时追加 `--check`。主机检查不会下载 Release 或修改主机，PLAN 表示正式安装可自动补齐，BLOCKED 表示需要先解决的冲突。检查结果不代表已经部署。

### 为什么 root 可以启动安装，但不能运行应用

应用、数据库、Magpie 和更新控制器只能以专用非零 UID/GID 运行。私网入口通过受保护的 UNIX 套接字核对连接对端 UID；如果应用本身是 root，它就可以变成任意 UID，主人边界失效。因此 root 只负责创建账号、目录、固定运行时和系统单元。应用初始化前，安装器 fork 并永久降权到 `pivot2`；更新控制器随后以独立的 `pivot2-updater` 运行。

安装器自动登记 `pivot2-v1.service`，完成首次初始化后停止该服务，建立同版本受控更新槽、只读数据库角色、root 管理的 v3 profile 和最小 Polkit 规则，再重新启动应用与 `pivot2-v1-updater.service`。Polkit 只允许更新账号对精确的 `pivot2-v1.service` 执行 start/stop，不授予 sudo、shell 或任意 unit 权限。共享 Nginx、8441、DNS、证书和外部主人认证仍由入口负责人配置；安装器不代绑模型、Agent 或账号。

发行附件恰为四份：`pivot-release.json`、`pivot-release.jsonl`、`pivot-X.Y.Z-linux-amd64-source.tar` 和更新用的 `<SHA-256>.tar`。用本机 gh 和明确指定的根验证前两份的 Actions 证明；签发者是原仓同一提交的 `.github/workflows/tag-candidate.yml`，来自精确标签和 GitHub 托管运行器。证明绑定两份资源摘要和长度。首装仅下载前两份和首装 USTAR，校验清单、全部文件及更新投影。没有额外的 release-channel 配置。只使用本机已经获准并核实的 Magpie 二进制，不从目标制品执行任何引导脚本。新装仅使用该版本独立核准的依赖锁和离线 wheelhouse。兼容 glibc 2.28 的 wheel 摘要变更会改变安装基础摘要；已有实例不能靠网页更新更换这套基础，基础不匹配时停止，须另行审核迁移。PostgreSQL 16 仍由安装器按锁定摘要单独安装。

### 仅限已批准的内网候选

下列 `--snapshot` 使用独立本地目录，只允许 `internal-candidate`，不是正式发行替代路线。


1. 从批准的内网发行说明取得版本、提交、Git tree、引导器和 Ed25519 公钥独立 SHA。不能让待验目录或同一下载来源自证；执行第一行引导器之前先独立校验它的文件摘要。下载来源未准备好就报告缺授权或发行材料，不假造正式 URL。部署 AI 可从获准的固定内网代码/构建来源取入已审核快照，浏览器用户不下载制品。快照是包含 `manifest.json`、`manifest.sig` 和 `files/` 的真实目录，不需创建离线压缩包、不运行未验源码的构建脚本。
2. 签名负载是无换行、ASCII 转义、排序键和紧凑分隔的规范 JSON；Ed25519 原始签名 64 字节。沿用原首装的版本、平台、序列、时间、引导器与官方 Magpie 锁字段及 `files`、`file_sizes`，删除两个归档字段，另外签入 `mode=intranet-http`、`purpose=pivot-intranet-source-v1`、`channel=internal-candidate`。 `files` 和 `file_sizes` 的路径都相对 `files/`；必须含同一构建的产品运行源码、可加载的 `frontend/dist`、本项目说明与 Knot 清单及锁定的 wheelhouse。禁止重签不同提交、未登记成员参与安装、软链接和路径越界；原首装包与更新清单都不能用于此入口。
3. 已经独立验过的引导器由部署 AI 在非 root 专用账号上运行。下方变量必须来自真实审批或本机预检，不是默认值。首轮先带 `--check`，只核签名、文件、前端入口和依赖锁，不启动；全部审批和环境就绪才去掉 `--check`。官方 Magpie 文件由受信来源独立取得，不自动联网补拉。不会要求用户交 Pivot 密码。

```sh
/usr/bin/python3 -I -B "$VERIFIED_BOOTSTRAP" --mode intranet-http --origin "$APPROVED_HTTP_ORIGIN" \
  --version "$VERSION" --build-commit "$BUILD_COMMIT" --build-tree "$BUILD_TREE" \
  --bootstrap-sha256 "$BOOTSTRAP_PIN" --key "$INDEPENDENT_PEM" --key-sha256 "$PEM_PIN" \
  --snapshot "$AUTHORIZED_SNAPSHOT_DIR" --root "$NEW_PRIVATE_ROOT" --python "$PY312" \
  --python-sha256 "$PY312_PIN" --pg-bin "$PG16_BIN" --magpie "$OFFICIAL_MAGPIE_FILE" \
  --ingress-uid "$APPROVED_CONNECTOR_UID" --check
```

### 共用：仅在相应模式已获准后接入

4. 系统管理员核对专用系统账号、父目录、源快照与 `installation.json` 中的域名和接入 UID，将已钉定的相同引导器副本置于管理员独占路径，再审核并登记本次单元。在此之前不触碰已有 systemd 单元、网关、DNS、证书或防火墙。保护脚本把该入站配置和运行时的摘要一同固定进单元绑定；修改批准来源和 UID 要重新审核，不允许直接编辑安装记录提权。
5. 本机 `ExecStartPost` 必须从专用套接字读到本次实例的 `pivot2-intranet-http-v1` 健康状态。同一服务账号不能读取工作台。确认只有主人专用加密通道能经批准的专用 UID 接入套接字。原样保留 Host、Origin、Cookie、Set-Cookie 和原始路径，清除 Authorization、Proxy-Authorization、自报身份、Forwarded 和 X-Forwarded-*。不公开 Worker、PG、Magpie 回环端口。单独使用该域名。先核对未配对浏览器能打开欢迎页，不能访问业务 API、事件流和 Magpie，无 Basic 挑战。
6. 由主人在服务器终端运行安装结束时显示的命令获取确认码，自行完成密码或配对。操作方式、风险、旧实例迁移和恢复详见[部署 Pivot](README.md)。勿收集、打印或代填主人的密码、确认码、供应商密钥和设备票据。
7. 分别用获准电脑和手机验证受保护的工作台。未设密码时新配对会取代旧设备。供应商首次授权由用户本人按官方提示操作，部分回调需要在服务器上完成。Worker 同样独立接入。缺少模型或 Worker 不影响服务启动。只在实际通过后交付 `http://已确认域名/pivot2/`。版本更新、重启和回滚仍需按原受审链验收。

## 附录：旧模式，仅 HTTPS 与本机

下方命令及管理员步骤只属于旧 cloud（HTTPS）和 local，不适用于本版 intranet-http，也不是第二条用户入口。

## 输入和信任

- Linux x86_64（glibc 2.28+），独立服务账号与隔离组，非 root，受信父目录下新建私有安装根（不要直接指向已有部署）。配置、密码和库在 `state/`，应用在 `app/`，解释器在 `runtime/`。系统安装引导用受信的系统 Python 3.6.8+ 和 /usr/bin/openssl 3；应用按此候选固定受信的原生 Python 3.12 + venv/pip、PG16 的 postgres/initdb。需要管理员核过的 Python 3.12 真实绝对路径（非链接）、独立文件 SHA 和所属系统标准库。不会从 PATH 自动找解释器。Debian 13 的默认软件名对应版本可能不同，不得仅据“已安装 Python 和 PG”判定就绪。
- 只从**已批准的发行说明**取得以下信息。脚本独立 SHA 和公钥 PEM 字节 SHA 必须由可信渠道钉死，不能从同一个待验证下载目录自证。用户不需要 Git。不可 `curl | sh`，不传密钥。不要把示例变量当成实际发布地址。
- `--source` 仅接受固定的 HTTPS 原点，无路径、跳转、凭据或查询参数。清单在 `/install/v1/<版本>/manifest.json` 和 `manifest.sig`；制品在 `/install/v1/blobs/<SHA256>.tar.gz`。离线把 `--source "$SOURCE"` 换为 `--offline "$ABSOLUTE_MIRROR_ROOT"`，目录结构相同，另加 `--magpie "$OFFICIAL_MAGPIE_FILE"` 指向独立取得的官方文件。离线模式不降级网络拉取。不要把第三方程序混入 Pivot 发布件。
- 仅在网络政策允许时，从锁定的官方地址独立取 Magpie 0.1.5565，校验签名清单与锁文件中的 SHA、实际字节数；仅下载，不在此处授权第三方插件或账号。依赖用离线 wheelhouse + 完整 SHA，不在安装时浮动解析 PyPI。允许尚未配置供应商；模型列表为空不代表安装失败，更不能声称已可推理。默认主端口 18771，主端口 +1 为私有数据库、+2 为模型网关、+3 为本机 Magpie 管理口；不公开这些端口或管理凭据。切换模式、重新部署或升级须走专门流程，当前首次安装拒绝已有目录。

```sh
# 请按已批准的发行说明填入变量；BOOTSTRAP_SHA256 与 PEM_SHA256 来自独立信任锚。
set -eu
umask 077
: "${BOOTSTRAP_URL:?缺少受信引导器 URL}" "${PEM_URL:?缺少公钥 URL}"
: "${BOOTSTRAP_SHA256:?缺少独立脚本摘要}" "${PEM_SHA256:?缺少独立公钥摘要}"
TEMP_DIR=$(mktemp -d)
BOOTSTRAP="$TEMP_DIR/pivot.py"
PEM="$TEMP_DIR/key.pem"
get() {
  status=$(curl -q --proto '=https' --silent --show-error --fail --max-time 60 \
           --max-filesize 1048576 --output "$2" --write-out '%{http_code}' -- "$1")
  test "$status" = 200
}
get "$BOOTSTRAP_URL" "$BOOTSTRAP"
get "$PEM_URL" "$PEM"
printf '%s  %s\n' "$BOOTSTRAP_SHA256" "$BOOTSTRAP" "$PEM_SHA256" "$PEM" | sha256sum --check --strict -
set -- --mode cloud --origin "$ORIGIN" --version "$VERSION" --key "$PEM" --key-sha256 "$PEM_SHA256" \
       --source "$SOURCE" --root "$NEW_ROOT" --python "$PY312" --python-sha256 "$PY312_SHA256" --pg-bin "$PG16_BIN"
# 仅本机：将 --mode cloud --origin "$ORIGIN" 换为 --mode local。不要增加公网站点。
/usr/bin/python3 -I -B "$BOOTSTRAP" "$@" --check
/usr/bin/python3 -I -B "$BOOTSTRAP" "$@"
```

旧模式的 `--check` 同样只验清单、签名、引导器、压缩包和所有文件的路径/摘要/长度，不运行载荷，也不代表依赖可用。需要只读核对旧模式的本机条件时使用 `--check-host`。实际安装先汇总核对账号、运行依赖、本机端口、systemd 与内网 Unix 套接字能力，再联网校验制品；全部通过后才校验官方程序、准备运行时与初始身份。文件准备成功不等于服务已启动。

## 管理员接续与撤回

1. 准备服务时，管理员将同一受信引导器复制到 root 独占的 `/usr/local/libexec/pivot2-v1/bootstrap.py`；**复制后**再次对照独立 SHA 复核，整个路径仅管理员可写。已存在不同版本时停止，不能覆盖。系统服务由 `/usr/bin/python3 -I -B -S` 执行这个保护程序，只有它能用单元里固定的摘要验证 `runtime.seal`，核对原生 3.12、`runtime/bin/python` 和 `runtime/pyvenv.cfg` 对象、摘要和权限，再在同一文件描述符上进入虚拟环境。`venv --copies` 不提供独立标准库，不代替系统运行时的管理与更新；升级或替换基础解释器之后须重新审核，不能复用旧绑定。不能拿 `runtime/python3.12/…`、`bin/python3`、系统解释器做替代。
2. 管理员单独核实服务名 `pivot2-v1.service`、安装根和端口均未被其他部署使用。不要直接把可被普通账号改写的单元作为 root 执行。把生成的单元**复制到管理员独占的暂存文件后审阅这一个副本**，仅允许 `User/Group` 为指定非零账号/隔离组、两个固定的 Python 命令和本安装根。审核并做 `systemd-analyze verify` 后，获得授权才登记到系统单元目录，执行 daemon-reload、enable --now；不覆盖同名文件。
3. `ExecStartPost` 要求就绪探针通过。手动复验由专用账号执行审核后单元 `ExecStartPost=` 对应的完整保护命令，不直接运行运行目录里的 Python。本机模式仅限本机浏览器。内网模式同时验证 UNIX 对端身份、受保护的套接字、应用/实例版本和未登录跳转，不能以监听端口替代。失败先看本单元的去敏错误；切勿向外发送日志或原始状态目录。
4. 管理员仅审核已批准的同机接入组件连接 `/run/pivot2-v1/owner.sock` 的隔离组权限，不由安装器改动网关；远端网关不能直接连接本机套接字，若无已授权同机接入组件，停在此处。目录 0750、套接字 0660。只接专用 HTTPS 域名，保留精确 Host 与浏览器真实 Origin，清理客户端转发头；禁止路径归一化绕开产品边界。不能把 Worker、数据库、Magpie 工作台或网关的 TCP 端口暴露给公网。不得未经授权安装、修改或重新加载现有代理。
5. 从企业内网核对内网 DNS 的 A/AAAA、域名、企业证书完整链及 SNI、实际 `/api/health` 的 `contract=pivot2-cloud-v1`、`version` 与 `state/instance` 的非敏感标识、`/pivot2/` 未登录 303 到 `/login`。电脑、手机分别在公司网络或授权 VPN 上登录，确认会话不互踢、工作台消息和实时流可用，SSH 退出及重启后地址不变。缺任一证据只报本段已验证范围。
6. 校验或取件失败不会创建目标安装根。首次准备失败将**仅本次新建的根**隔离到同级的 `.incomplete-…` 目录；可能含私有状态，不外发、不自动删除。意外中断遗留的目录需人工核实，不自动重置旧库。服务启动失败只撤本次登记的单元；入口失败只复原本次目标站点修改并验证原站。未完成恢复不可报正常。此候选不提供跨版本数据库回退，不更改既有发行升级器的白名单、来源、信任锚和保护逻辑。
