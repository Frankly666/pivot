# 维护者发版：GitHub 同仓，原工作台地址不变

本目录是发布维护手册，不是首装教程。Pivot 用户不填发布 URL、GitHub Token 或域名，
也不去 GitHub 下载。受审 U1 发布控制器访问固定的公开主仓
[Frankly666/pivot-agent-console](https://github.com/Frankly666/pivot-agent-console)，
用户仍在原内网工作台查看和确认更新。只有六个产品 Python 根和同构建 Web 前端能网页更新；
启动器、控制器、运行时、数据库迁移、Worker、Magpie、插件和用户数据不由此包更新。
旧安装如何首次接入 U1 见 [网页更新契约](../../docs/WEB_SERVER_UPDATE.md)。

**当前未启用正式发布。** 模板并非线上 workflow；下列写操作必须由获准维护者在真实验收及
公开许可通过后亲自执行。从未批准的源码候选、内网实例、私有 QA 仓、日志、数据库、凭据或
生产私钥取得的内容不能放进公开仓、工作流日志或制品。当前不自动公开任何候选。

## 一次准备

1. 核实仓 ID **1487027785**、公开仓名、发布权限；分别保护发版代码/工作流、版本 tag 和
   `release-channel` 分支。让管理员先建经审核的发布分支，初始内容不必包含 feed。
   禁止强推、删除、随意改动；只给受审发布身份晋升权。若规则要求 PR，
   正式晋升主体与审批方式应事先设计，不要为一次发版临时绕过保护。
   在设置中启用[不可变 Release](https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/establish-provenance-and-integrity/prevent-release-changes)。
2. 受审审批人控制一把独立 Ed25519 审批钥，发行签名者控制另一把 Ed25519 发行钥；
   不把任一私钥放进仓、构建 job、产品服务器或用户聊天。发行公钥由主管理员用独立
   可信渠道钉入 U1 根管理的 profile。维护者在独立签发环境另存规范信任 JSON，
   包含如下五个字段（`v` 为整数 1；两个公钥均是原始 32 字节的小写 hex）：
   `v`、`repository`、`repository_id`、`release_public_key`、`approval_public_key`。
   信任 JSON 的 SHA-256 从受保护记录独立取得，不能从待验目录或同一份公仓下载自证。
   当前 v1 只有一个发行公钥；轮换或泄露要独立重审宿主信任，不接受下载源自报新钥。
3. 只有通过公开源码、界面素材、第三方署名/许可和日志审查的代码才能进公开 tag 构建。
   补齐独立批准的 Linux/amd64 Python wheel hash lock
   `packaging/release/python-linux-amd64.lock`，把锁摘要设置为仓变量
   `PIVOT_CI_PYTHON_LOCK_SHA256`。缺锁即停，不用浮动依赖替代。
   审核[只读 tag 模板](workflows/tag-candidate.yml)后才可移到 `.github/workflows/tag-candidate.yml`。
   它只做真实构建、公共回归及摘要，不上传任何候选、私有用例和测试报告。
   固定 Action 版本须单独审核，CI 不需要写 Token 或密钥。
   Linux 首装另用 `packaging/release/python-runtime-linux-amd64.lock`，只能是上述
   CI 锁中经独立批准的运行依赖子集。每行一个标准化名称、精确版本和一个
   `--hash=sha256:<64 位小写摘要>`，不加注释和空行。只把这些对应的
   Linux/amd64 Python 3.12 wheel 放在空的受审目录 `$RUNTIME_WHEELS`，不含测试工具。
   独立渠道给出运行锁的 `$RUNTIME_LOCK_SHA256`；本地计算结果不等于批准。
   若团队把后续执行也自动化，签发/发布只能使用受保护的已审核 job 和批准环境；
   CI 的仓写权限仅授给发布 job，本工具不会替管理员配置。

## 一次发布

下面示例变量由受审记录填入。维护者使用已装项目依赖的受信 Python；代码 checkout 必须与
签发工具和其依赖分别受审，签发者不执行候选项目的 Python、npm 脚本或 workflow。

1. **固定提交、附注 tag、构建。** 审核产品提交及 Git tree 是否可对外，保护标签
   `vX.Y.Z` 后才触发只读构建。出包前在受信 Linux/amd64 构建环境复现同一锁定构建，
   设置 `VITE_PIVOT_BUILD_ID` 为完整提交 SHA。构建完成后，工具核其 HTML 的真正入口和完整
   dist 摘要，并将完整 tag ref、事件类型、工作流 ref、run ID 和 attempt 绑定到收据。
   直接查看受审 tag-only workflow 的精确运行尝试，从该次 job 取得打印的规范收据和摘要。
   不能用作者转述、同 SHA 的普通分支 push 或另一 attempt 冒充。候选构建和审批人的独立重建
   都须匹配该收据。潜在不公开的完整验收材料只留在受信环境。

   ```sh
   export VITE_PIVOT_BUILD_ID="$BUILD_COMMIT"
   npm --prefix "$BUILD_REPO/frontend" ci --ignore-scripts --no-audit --no-fund
   npm --prefix "$BUILD_REPO/frontend" run build
   python -B scripts/pivot_release.py measure-build --repo "$BUILD_REPO" \
     --commit "$BUILD_COMMIT" --version "$VERSION" --run-id "$BUILD_RUN_ID" --run-attempt "$BUILD_RUN_ATTEMPT" \
     --git-ref "$VERIFIED_TAG_REF" --ref-type tag --event push \
     --workflow-ref "$VERIFIED_WORKFLOW_REF" --workflow-sha "$BUILD_COMMIT" \
     --out "$PRIVATE_DIR/build-evidence.json"
   ```

2. **只读构建发布件。** 给 `prepare` 传规范 JSON 版本描述，恰好包含
   `v,commit,tree,version,sequence,schema,worker_protocol,base_sha256,published_at,expires_at`；
   `v=1`，日期用 UTC 秒，最长 30 天。对应运行基础必须经独立现场核对，不能以仓内
   声明自证。兼容文件是 v1、`build_id` 与提交相同，以及 `apis,runners,renderers,builtins`；
   说明文件是 v1、`build_id,version,locale,features,improvements,fixes`，
   `locale=zh-CN`，不能放私有测试数据。输入 JSON 使用 ASCII 转义、按键排序、
   紧凑分隔、无换行，例如 Python 的
   `json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(",", ":"))`。

   ```sh
   python -B scripts/pivot_release.py prepare --repo "$BUILD_REPO" \
     --spec "$RELEASE_SPEC" --build-evidence "$PRIVATE_DIR/build-evidence.json" \
     --compatibility "$COMPAT_JSON" --notes "$SIGNED_NOTES_JSON" --out "$BUNDLE"
   ```

   输出目录必须全新。包是确定性普通文件 USTAR，名为 `<SHA256>.tar`；源来自
   精确 Git 对象，不拷贝整个 checkout。不能追加插件、迁移、运行时、生产配置、密钥、
   映射文件、内部测试证据。发行包的 `release-subject.json` 绑定仓 ID、提交、tree、
   tag、版本、序列、manifest 摘要、包长和摘要以及已核的构建收据。

   **再生成独立首装清单。** 热更包不含启动器、Worker、迁移或依赖，不能当首装包。
   下面另从同一个 Git 提交的运行文件白名单、同一份已核 Web 构建和锁定 wheel
   生成 `installation-manifest.json`；不复制工作区配置，不执行候选引导器。
   内网入口、Python、Magpie 本体、域名和受信公钥仍按首装手册独立准备。

   ```sh
   python -B scripts/pivot_release.py prepare-install --repo "$BUILD_REPO" --bundle "$BUNDLE" \
     --wheelhouse "$RUNTIME_WHEELS" --runtime-lock-sha256 "$RUNTIME_LOCK_SHA256"
   ```

   获授权的发行者在独立受信环境复核清单及全部输入后，只签该清单的原始字节。
   不要把钥带进构建或审批环境。验签工具在独立重建的 `$REVIEW_REPO` 上重算投影。

   ```sh
   # 仅发行者离线执行第一条。第二条只需分离签名和独立钉住的公开记录。
   openssl pkeyutl -sign -rawin -inkey "$OFFLINE_RELEASE_KEY" \
     -in "$BUNDLE/installation-manifest.json" -out "$PRIVATE_DIR/installation-manifest.sig"
   python -B scripts/pivot_release.py bind-install --bundle "$BUNDLE" --review-repo "$REVIEW_REPO" \
     --trust "$ADMIN_TRUST_JSON" --trust-sha256 "$INDEPENDENT_TRUST_PIN" \
     --runtime-lock-sha256 "$RUNTIME_LOCK_SHA256" --installation-signature "$PRIVATE_DIR/installation-manifest.sig"
   ```

   输出 `pivot-$VERSION-linux-amd64-source.tar` 和 `distribution-subject.json`。
   后者将首装清单与归档摘要、长度、运行锁摘要和原热更发布件绑定在同一次审批中。
   仅有相同提交号不够。若失败，隔离未完成的候选目录，重新从空目录生成，禁止补写覆盖。

3. **独立验收和授权，再签名。** 审批人在独立的受信 checkout（`$REVIEW_REPO`）重建同一提交的
   前端，保留真实 `frontend/dist`，用该目录核对经独立取得的 tag job 原始收据。
   `approval-template`、`seal`、晋升及核查都从该 checkout 的批准 Git tree
   按路径重算六个 Python 根的内容摘要，并核独立构建得出的 dist；候选和审批不能共用同一份
   未重建的 dist。签发命令只读 Git 对象和编译产物，不运行候选代码。
   独立验收还须确认 Linux/systemd、同网址双真实前后端、原数据库、任务及插件、失败和恢复，
   不拿合成测试充当真实通过。由有权主体明确批准同一制品公开及第三方许可。保留各自可信文件，
   不传给公开项目。先确定保护分支的真实当前提交 `CHANNEL_HEAD`；
   仅管理员确认从未存在 feed 时加 `--first-release`。下面生成待签数据而非批准。
   独立审批人读完实际证据再用自己的钥签；受信发行者分别签精确的 manifest 原始字节。
   签名示例在各自离线机运行，不能把钥挪到普通 checkout 或 CI。

   ```sh
   python -B scripts/pivot_release.py approval-template --bundle "$BUNDLE" \
     --trust "$ADMIN_TRUST_JSON" --trust-sha256 "$INDEPENDENT_TRUST_PIN" \
     --runtime-lock-sha256 "$RUNTIME_LOCK_SHA256" \
     --acceptance "$INDEPENDENT_ACCEPTANCE" --clearance "$PUBLIC_DISTRIBUTION_CLEARANCE" \
     --observed-ci-evidence "$VERIFIED_TAG_JOB_BUILD_RECEIPT" --review-repo "$REVIEW_REPO" \
     --expected-channel-head "$CHANNEL_HEAD" --out "$PRIVATE_DIR/approval.json"

   openssl pkeyutl -sign -rawin -inkey "$OFFLINE_APPROVAL_KEY" \
     -in "$PRIVATE_DIR/approval.json" -out "$PRIVATE_DIR/approval.sig"
   openssl pkeyutl -sign -rawin -inkey "$OFFLINE_RELEASE_KEY" \
     -in "$BUNDLE/manifest.json" -out "$PRIVATE_DIR/manifest.sig"

   python -B scripts/pivot_release.py seal --bundle "$BUNDLE" --trust "$ADMIN_TRUST_JSON" \
     --trust-sha256 "$INDEPENDENT_TRUST_PIN" --approval "$PRIVATE_DIR/approval.json" \
     --approval-signature "$PRIVATE_DIR/approval.sig" --manifest-signature "$PRIVATE_DIR/manifest.sig" \
     --review-repo "$REVIEW_REPO" --out "$PROOFS"
   ```

   `seal` 分别验两个可信公钥、精确 subject 和 24 小时审批期限，重新解包验每个文件，
   核前端、兼容、运行基础及说明。通过才生成唯一 `feed.json`。前一阶段的 SHA 只是
   证据标识，不是授权；合成测试钥或合成工件不能批准这条正式路径。

4. **发布 GitHub Release，暂不晋升。** 通过上述正式验收和公开审批后，授权维护者只把
   已准公开的两份制品附入精确既有附注标签的草稿，不多不少。不要附 `$BUNDLE/*`、
   私有收据、基础配置、单独签名文件或执行日志。首装归档已内含独立的首装签名。
   发布后 GitHub 资产和 tag 不可变；Release 正文不影响客户端，也不用设置 latest。

   ```sh
   gh release create "$TAG" "$BUNDLE/$ARCHIVE_SHA.tar" "$BUNDLE/pivot-$VERSION-linux-amd64-source.tar" \
     --repo Frankly666/pivot-agent-console --verify-tag --draft --latest=false --title "$TAG"
   gh release edit "$TAG" --repo Frankly666/pivot-agent-console --draft=false --latest=false
   ```

5. **先远端重验，后原子晋升。** 工具核唯一仓和同一 run/attempt 的成功记录、tag 到 commit/tree、
   非草稿且不可变的 Release，再从固定入口分别读取首装和热更资产，核对字节和 SHA。GitHub
   [运行尝试 API](https://docs.github.com/en/rest/actions/workflow-runs#get-a-workflow-run-attempt)
   可能只返回短 ref 名；必须另有从真实 tag-only job 独立取得并经签字绑定的完整 ref 收据。
   通道验证过去的 feed 签名、版本和序列，拒绝倒退或换件。

   **只在同一个获准操作窗口内**重新运行计划并立即提交。请求 JSON 本身没有 GitHub 服务器端
   授权期限；不得存为延后执行的凭证。过期、提交报错或失去回执时，不重新发送旧请求。
   只执行核查命令确认当前分支的实际状态；它可以报告发布确已发生但批准或签名已过期。
   真实 Raw 路由与按 commit 取的 feed 都等于批准快照才报告已晋升。

   ```sh
   python -B scripts/pivot_release.py plan-promotion --bundle "$BUNDLE" --proofs "$PROOFS" \
     --review-repo "$REVIEW_REPO" --trust "$ADMIN_TRUST_JSON" --trust-sha256 "$INDEPENDENT_TRUST_PIN" \
     --out "$PRIVATE_DIR/promotion.json"
   gh api graphql --hostname github.com --input "$PRIVATE_DIR/promotion.json"
   python -B scripts/pivot_release.py verify-promoted --bundle "$BUNDLE" --proofs "$PROOFS" \
     --review-repo "$REVIEW_REPO" --trust "$ADMIN_TRUST_JSON" --trust-sha256 "$INDEPENDENT_TRUST_PIN"
   ```

   请求固定仓、分支、`expectedHeadOid` 和唯一 `stable/feed.json` 文件。
   如果父提交变了，取新证据并重新批准；不强推、不改旧标签、不盲重试。
   将来若自动晋升，线上执行服务须在服务器端重验批准、期限和目标后才持有写权限；
   本地文件、README 或 GitHub 的提交父比较不能代替这道期限门禁。
   若丢回执但验证取得当前提交、批准父和两条准确 feed，原操作已成功，不再提交。
   之后已部署 U1 自行发现更新，只有实例主人点「更新并重启」才下载候选。

## 续签、回退和验收边界

稳定签名到期前可为**同一**版本、构建、序列、包和全部兼容材料续签，只改较新签发和有效期。
此时在 `prepare-install` 中加 `--reuse-install-manifest "$OLD_BUNDLE/installation-manifest.json"`，
并给 `bind-install` 使用原首装分离签名，复现同一个不可变首装归档，不重发资产。
续签 feed **不会**延长原首装清单的有效期（最长 30 天）；过期后新装必须发布更高版本。
使用原构建及收据，重新独立审批、签名并核实已有同一资产，不覆盖不可变 Release。
不要通过换旧文件或强退发布分支撤回发行；已记录高水位的实例不会重放同序列。
要修复已发版本，出同基础上更高版本、更新构建和更高序列；真正跨运行基础或 schema
的变更走另行管理员迁移。签名有效期降低旧缓存重放窗口，不提供即时全网撤回。

本地测试只能使用合成 Git 源、合成构建、临时测试钥和 GitHub 模拟响应。
它们不能替代真实 GitHub 权限、资产取件、公司主机出站、现场双版本和 systemd 验收。
