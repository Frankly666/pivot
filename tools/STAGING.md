# 维护者说明：从原仓正式 Release 准备并首装一个隔离实例

首装与网页更新共用**同一个来源**：原仓 `Frankly666/pivot-agent-console` 已发布、不可变、非 prerelease 的正式稳定 GitHub Release。没有签名频道、独立 Ed25519 发行公钥或发布工作流；信任来自**独立固定的 tag 与完整 commit SHA**（`tools/stable_source.py` 的 `PIN`）、随可信基础环境提供的 `tools/first_install_pin.json`（精确源码归档名、长度与 SHA-256），以及 GitHub 上该 Release 的仓库标识、不可变状态、附注标签和制品摘要。不从下载内容读取公钥、摘要或版本；不把分支、WIP、Demo、prerelease 或普通 tag 当稳定版。

## 当前状态：固定正式版尚未发布

`PIN` 为空，`first_install_pin.json` 是未填写的占位记录，原仓目前没有任何 Release 或 tag。因此 `stage_release`、`first_install` 都会以「No independently pinned official immutable Release」停止。这是预期行为，不是可绕过的检查。发布正式版时，维护者必须：

1. 在原仓创建**不可变**的正式稳定 Release（非 draft、非 prerelease），使用递增的 `vX.Y.Z` 附注标签，标签指向确定的完整 commit SHA，并附上由该 commit 生成的源码归档（`.tar.gz`）。把归档精确字节的 SHA-256 和长度作为独立信任材料，经受信基础环境交付，不放在下载包里。
2. 在可信检出中把 `tools/stable_source.py` 的 `PIN` 设为 `(tag, commit)`，并填写 `tools/first_install_pin.json` 的 `tag`、`commit`、`archive.name`、`archive.size`、`archive.sha256`。这些值与网页更新器 `tools/source_release_monitor.py` 读取的原仓 `/releases/latest` 身份一致；不得临时改成 `/releases/latest` 的响应内容。
3. 确认目标 Linux x86_64 主机已由部署方预备：非 root 实例所有者、可信 PostgreSQL `initdb`/`postgres`/`pg_controldata`、已配置的 Python 3.11/3.12 项目依赖、Node/npm（`frontend/package-lock.json` 固定 registry）、用户已授权的内网入口与专用 Magpie 端口。安装器不安装系统依赖，不读取或复制凭据。

## 只读暂存（不启动、不切换）

在 Linux x86_64、Python 3.11 或 3.12 上，从可信检出目录调用：

```bash
python -m tools.stage_release --root "$PRIVATE_STAGE"
```

- 目录由当前用户拥有、权限 0700、路径不能有符号链接。不传公钥、私钥或令牌。
- `release_identity()` 只读原仓 `/repos/{REPO}`、`/releases/tags/{tag}`、`/git/ref/tags/{tag}`、`/git/tags/{sha}`，核对仓库 ID/可见性、不可变正式状态、附注标签与固定 commit；`archive_identity()` 再从该 Release 的 assets 核对独立固定的归档名、长度与 `sha256:` 摘要。
- 从 `github.com/{REPO}/releases/download/{tag}/{name}` 或 GitHub 资产 CDN 下载该归档，重新计算完整 SHA-256；只接受清单内的普通文件、无链接、无执行位。随后用 `git fetch` 取同一附注标签并逐文件比对归档 blob 与 Git blob。缺固定正式版、信任材料或校验失败即停止，不回退到源码分支。
- 标准输出为 JSON，`directory` 是全新的 `inactive-*` 目录，含 `payload/` 与 `pin.json`。这一步不激活服务、不改数据库或配置，也不是用户第二种安装方式。

## AI 首装调用

这一步由执行 README 安装提示词的 AI 处理，前置条件见上。调用形态：

```bash
"$FOUNDATION_VENV/bin/python" -I -B "$FOUNDATION/tools/first_install.py" \
  --install-dir "$NEW_PRIVATE_DIRECTORY" --pg-bin "$TRUSTED_POSTGRES_BIN" \
  --magpie-port "$DEDICATED_MAGPIE_API_PORT" --magpie-web-port "$DEDICATED_MAGPIE_WEB_PORT" \
  --internal-url "$APPROVED_INTERNAL_PIVOT_URL"
```

可选 `--proxy` 与 `--ca` 只用于部署方预备的无凭据 HTTPS 出口和 CA bundle：它们只传给 `git fetch` 与 npm 构建子进程，GitHub API/制品下载仍走直连 HTTPS，不继承调用方的凭据或其它环境。安装器按同一固定 Release 重新核验并下载归档，逐文件比对 Git blob，用 `source_update_stage._build()` 从该版本的锁定依赖构建前端，再在新目录独占创建 PostgreSQL 数据目录、SCRAM 口令、数据库 `pivot_<24 位实例 ID>` 与实例档案，并执行该检出内的 Alembic 迁移。最终把预绑定的 127.0.0.1 监听 fd 交给 `tools/source_service.py` 启动真实 Pivot。拒绝现有安装目录、被占用端口或不完整制品。

- `local-ready` 输出说明本机 API 与已构建前端文件已实际响应，托管进程仍在运行；`local_port` 供已授权的内网入口连接，`internal_url` 初始仍是待验证地址。AI 必须独立从该地址检查页面和 API 后才能报告内网可用；不能验证就明确写「内网入口未验证」，不能把 localhost 当最终链接。
- 在已授权的进程托管方式中保持安装器运行；退出会关闭它自己的 Web 与 PostgreSQL 子进程，并保留新目录供恢复或诊断。只需重启原实例时，用 `--install-dir`、`--pg-bin` 加 `--resume`：它复核固定 pin、激活记录、档案、数据库簇标识和原端口，不重新下载或迁移。
- 服务启动后由 `tools/source_release_monitor.py` 每 300 秒读取原仓 `/releases/latest` 的不可变正式 Release。首装与网页更新因此指向同一原仓正式来源；仓库/tag/commit 身份核验不等于密码学签名，网页更新还需 `docs/source-web-update.md` 所述的可信所有者入口与确认流程。
- Magpie 的模型供应商授权由用户在自己的浏览器完成，不读取旧网关凭据。系统服务注册、生产签发和网页热切换不在首装范围内。

## 隔离测试

```bash
python -m pytest tests/test_stable_source.py tests/test_stable_first_install.py -q
PIVOT_STABLE_INSTALL_E2E=1 python -m pytest tests/test_stable_install_e2e.py -q
```

测试用本地临时 Git 仓、固定 tag/commit 的固定 fixture 归档与模拟 GitHub API 响应，覆盖正式版缺失时停止、草稿/prerelease/可变/错 tag/错 commit、制品摘要不符、归档与 Git blob 不符、入口结构与端口校验。E2E 另用真实 PostgreSQL、迁移与真实 Pivot 服务验证 `local-ready`；仅 GitHub 读取、npm 构建和非 Linux 主机的 OS 身份检查被 fixture 替代。都不证明线上正式发布、真实内网入口或授权模型供应商已就绪。
