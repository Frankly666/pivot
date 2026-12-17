# Pivot

**在自己的服务器上运行的 Agent 工作台。** 在浏览器里交代任务，让 Worker 上的 Agent 执行，再回到任务卡看进度、结果和执行记录。需要补充要求，就在原任务里继续说。

```mermaid
graph LR
  A[工作台派活] --> B[Worker 执行]
  B --> C[任务卡查看结果]
```

*上图为工作流程示意。*

例如：**「核对我提供的发布清单，列出还缺哪些验证，并标注对应条目。只读，不改文件。」**

## 用 AI 安装

每人部署到自己的 Linux x86_64 服务器，再用电脑或手机浏览器打开自己的工作台。首装只用本仓 [GitHub Releases](https://github.com/Frankly666/pivot-agent-console/releases) 中**你从 GitHub 独立读取并指定**的固定不可变正式稳定 Release：精确的 `--tag vX.Y.Z` 和完整 40 位 `--commit`，默认 source channel 为 `stable`；仅测试实例显式传 `--source-channel test`，它读取同仓的测试 prerelease。仓库里没有、也不会有「已提交的 pin／公钥／频道文件」：tag 提交必须先于该 Release 的源码包生成，提交自身无法写入自己的包摘要。正式稳定 Release 发布后，调用方必须先**独立**从原仓 GitHub 读取最新已发布的不可变正式稳定版本（非 prerelease），取得该版本的精确 tag 与完整 40 位十六进制 commit SHA 并独立核对，再把下面这段交给能操作目标服务器的 AI，无需先手动克隆。

```text
请在我指定的 Linux x86_64 服务器上部署 Pivot。先确认目标服务器和操作授权。只使用此仓：https://github.com/Frankly666/pivot-agent-console/releases。从 GitHub API 独立读取：该 Release 属于本仓且公开、已发布、不可变（immutable）、非 draft、非 prerelease；annotated tag 精确指向一个完整 40 位 commit SHA；源码制品是上传完成的 `pivot-<版本>.tar.gz`。把读到的精确 `--tag vX.Y.Z` 与 `--commit <40hex>` 作为首装参数，并独立核对这两个值，不要从下载响应或本仓文件里取，也不要改用普通分支、WIP、Demo、只有标签没有 Release 的版本、旧体验包或第三方镜像；下载响应自带的摘要／公钥不是独立信任来源。稳定入口不得看到 prerelease；只有明确的测试实例才用 `--source-channel test` 且只接受同仓 prerelease。

从经独立核验、与该版本匹配的受信基础环境获取首装工具和运行依赖；先自行完成受信检出或获取，不要求我手动克隆。按同版 tools/STAGING.md 的 AI 首装步骤，确认非 root Linux、受信 PostgreSQL 二进制、已配置 Node/npm、专用 Magpie 端口、我已有的授权内网入口，并为该实例准备一个独立的私有 `--update-key-file`（0600、32–128 位字母数字/下划线/短横线，随机生成，与管理令牌不同）。默认匿名访问 GitHub；只有共享出口的匿名 API 被限流时，才在这台服务器上准备一份仅本仓只读的私有 token 文件（0600，属主为实例用户）并传入 `--github-read-credential-file`。该文件只用于 `api.github.com`，不进浏览器、日志或仓库；不配置时行为不变。限流、凭据无效或网络失败只表示暂时无法检查，不能当成没有新版。用 tools/first_install.py 传入上述 `--tag`、`--commit`、`--update-key-file`（正式实例不传 `--source-channel`，测试实例才显式传 `test`）：它自动从原仓固定 Release 下载源码包，核验仓库身份、Release 状态与 annotated tag 指向的 commit，逐文件比对源码包与精确 commit 的 Git tree blob，禁止链接和额外文件，再做构建、独立 PostgreSQL、Alembic 迁移和启动；channel 绑定到该实例的 source service 与激活记录，重启和热更新都不会换频道。首装直接从已校验的 `--internal-url` 精确派生更新 origin（协议＋主机＋端口，无路径），并以受管更新模式启动 source service，因此网页更新在第一次启动就已启用，无需第二次启动、无需单独更新服务器或 Pivot 账号；激活记录只绑定 origin、密钥文件与密钥摘要，不记录密钥内容。入口必须识别实例所有者、丢弃客户端伪造的 `X-Pivot-Update-Key`／`X-Pivot-Owner-Session`，仅对已授权的同源 `POST /pivot2/api/v1/user/source-update/prepare` 和 `/pivot2/api/v1/user/source-update/confirm` 两条路由注入这两项，密钥不得进入日志、浏览器或仓库；`--resume` 保持同一入口和同一把密钥，任何漂移都会被拒绝。不覆盖已有配置或数据、不擅自开放公网。它在前台托管新实例；用获准的进程托管方式保持它运行，不要关闭后再说安装成功。使用已有域名或受信的域名助手确定内网地址，接好授权入口后用该地址验证页面和 API，再给我实际版本及手机、电脑能打开的完整链接。若只通过本机检查，明确写“内网入口未验证”，不要给 localhost 充作最终链接。

把 Magpie 的模型供应商授权留给我在浏览器完成，不要索取或复制凭据。告诉我在哪里配置 Worker Agent，并在我配好后如何用一条只读任务确认从派发到结果都可用。
```

## 打开后的两步

1. **接通模型。** 打开 Magpie，在浏览器完成模型供应商授权，再选择已可用的模型。
2. **配置 Worker。** 在工作台配置执行任务的 Worker Agent，发一条只读任务，在任务卡确认结果已返回。

## 后续更新

首装即启用受管网页更新，更新仍在原网址完成：仅当你部署的版本已接入并实际验证过更新功能时，才在原网址的工作台查看更新说明和兼容性提示。不能确认兼容性或更新影响就停止。更新前保留原有配置、数据和插件，确认恢复方案；不要用首装覆盖现有部署。
