# GitHub 原生不可变发行：Pivot Linux amd64

已审核的 tag 工作流位于 `.github/workflows/tag-candidate.yml`，必须与 `workflows/tag-candidate.yml` 逐字节一致。它只在受保护的 annotated tag 上构建并出具 GitHub Actions 证明，不创建、不发布 Release。正式版以同一次运行的四件附件和不可变 Release 核验为准。只使用原仓库的 GitHub Actions 构建证明和 GitHub 不可变 Release，不配置 Pivot 私钥，不另设发布地址，不替换既有签章模式。部署目标为 Linux x86_64 上的 Web 服务。

## 维护者统一入口

候选提交的只读预检、单标签构建和可续跑隔离验收统一使用 `scripts/pivot_release_flow.py`，步骤和命令见 [隔离验收流程](../acceptance/README.md)。`preflight` 会先确认原仓身份、依赖锁、前序正式版、标签规则、占号和隔离主机；`tag` 只创建并推送符合全部条件的受保护附注标签；`accept` 只接收该次成功运行且符合声明的制品并在失败时续跑。该入口不会创建或发布 Release，正式发行仍须按本文由人工批准完成。

## 固定四件附件

- `pivot-X.Y.Z-linux-amd64-source.tar`：首次部署，含冷装基础、已锁定的离线 Python wheels、应用和编译后的新界面。
- `<Web 工件 SHA-256>.tar`：网页原址换版，与首装使用同一次构建、同一个提交和树，只含可更新的应用文件与兼容、基础和说明元数据。
- `pivot-release.json`：名录，绑定数字仓库 ID、正式 tag、完整 commit/tree、版本和序号、两包大小与摘要。
- `pivot-release.jsonl`：批准的 GitHub Actions job 为名录给出的证明，构建脚本不会生成、替代或伪造此证明。

## 构建和只读核验

创建附注标签之前，先对远端 `main` 上已经验收的完整 SHA 运行同一检查。提交不在 `main`，或 `Main release line` 检查没有成功，就不要打标签。失败的标签号也不能复用或移动：

```sh
GH_TOKEN="$READ_TOKEN" python3 -B packaging/release/check_main_acceptance.py --commit "$COMMIT"
```

以下命令描述受保护 tag 内部的构建入口。标签工作流会在安装依赖和打包之前重做上面的检查；不通过就停止，不构建、不发布。手工运行只产出候选，不能代替 Actions：

```sh
python3 -B scripts/pivot_github_native_release.py build \
  --commit "$COMMIT" --version "$VERSION" --dist frontend/dist \
  --wheels "$RUNTIME_WHEELS" --output "$CANDIDATE"
```

运行时锁是独立审核的严格 CI 锁子集；不放测试轮子、运行配置、账户凭据、数据库或日志。`--notes` 可传已审核的规范 JSON。同一运行基础后续更新，用 `--sequence N --previous-index /path/to/previous/pivot-release.json --verified-previous-sha256 "$VERIFIED_PREVIOUS_SHA"` 指定已独立验证的上个正式版名录。运行基础、数据库 schema 或 Worker 协议变化不走网页热更。

将真实 Actions 输出的 `pivot-release.jsonl` 原样放入候选目录。在该正式 tag 指向的干净 checkout（不加载附件内的代码）用可信系统的新版 GitHub CLI 验证：

```sh
python3 -B scripts/pivot_github_native_release.py verify-build \
  --version "$VERSION" --directory "$CANDIDATE" --gh /usr/local/bin/gh --run-id "$APPROVED_RUN_ID"
```

普通与冷装候选都将证明中的 invocation 与明确批准的 run ID、attempt 1 核对，并从当前 run（不是历史 attempt）复核仓库、tag、commit、workflow、push 和成功状态。重跑后即使旧证明有效也不再接受；冷装 `verify-remote` 同样需传 `--run-id`。这只代表“构建证明通过，未发布”。以下晋级说明适用于普通四件制品及 `update-baseline` 四件制品；后者只在隔离主机验证空机首装，两个 Web 更新项为 `not_applicable`。`foundation-only` 三件制品不进入正式发布。在独立隔离主机验首装、网页原址切换及失败保留旧版本。经批准的发布人在原仓正式 tag 建草稿，上传四件精确附件，确认开启 GitHub 不可变发行再授权发布。发布后再回读：

```sh
python3 -B scripts/pivot_github_native_release.py verify \
  --version "$VERSION" --directory "$CANDIDATE" --gh /usr/local/bin/gh
```

发布端 `gh` 走组织的验证访问，不给用户服务器发放 GitHub token。任一权限、证明、资产、标签或平台核验不符，不宣布通过。不覆盖已发布不可变 Release；保留旧服务，按新版本修复。

## 基础变更：显式声明与一次性可更新基线

- 模式取自受保护标签**所指的提交**。声明是普通非可执行 Git 文件，`packaging/release/foundation-only` 内容只能精确为 `foundation-only\n`，`packaging/release/update-baseline` 内容只能精确为 `update-baseline\n`，两者互斥。工作区文件、环境变量、标签命名和普通打包失败均不能切换模式。
- 预检对照前序正式版的提交投影、运行时锁、schema 与 Worker 协议。基础、schema 或 Worker 协议改变时必须有且只能有一个明确声明；三项均未改变时两个声明都必须不存在并走普通候选。`preflight-kind` 分别返回 `normal`、`foundation-only` 或 `update-baseline`，最终仍以实际冷装字节为准。
- `packaging/release/foundation-only` 继续产生 `github-foundation-only-v1` 三件仅冷装候选：三个 Actions artifacts 分别携带冷装 source tar、索引和证明，**总计三文件**，没有 Web tar、热更清单或独立更新槽。索引固定仓库、tag、commit/tree、版本、递增序号、时间、冷包大小与摘要、基础、schema、Worker 协议、已验不可变 Latest 的索引摘要以及原 run/attempt。现有三件 `v0.1.20` 不是四件正式版，不能通过本链路升级。
- `packaging/release/update-baseline` 是一次性跨基础构建的标准四件 `github-immutable-v1` 正式候选，不新增 source 类型。仅该声明允许本次构建的基础、schema 或 Worker 协议相对前序正式版发生变化；普通候选仍要求三项完全相同，冷装行为不变。
- 现有安装器和 updater 继续只验标准四件包，并在网页更新计划阶段按 foundation 摘要拒绝跨基础更新。旧实例不会因此获得跨基础网页热更能力；该声明生成的四件候选用于构建新的可更新基线。
- 该四件候选正式发布后，新实例首次以 `--github-stable` 正式安装时建立绑定新基础的更新槽。后续同基础版本必须移除 `update-baseline` 声明、把该正式版写入 `native-previous.json` 作为前序 pin，并按普通候选完成三项隔离验收，才能继续网页热更。失败、续跑或再次变更基础都必须重新人工批准和构建，不自动恢复、不复用失败标签。
- `verify-build`、`verify-remote`、`verify` 与 `verify-previous` 继续接受标准四件 NATIVE；`verify` 核对提交声明与制品形态一致，`verify-previous` 核对前序正式版提交声明，避免任意四件包在不声明的情况下改变基础。`foundation-only` 三件候选仍不是 Release，禁止建草稿、上传晋级或设为 Latest；现有正式读者和旧安装器不会接受三件 Latest。原实例不接收此候选，不清空数据、不切换网址。已占用标签不得移动、重用。
