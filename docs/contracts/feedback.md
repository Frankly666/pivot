# Pivot2 智能问题反馈中心

桌面端通过注册表挂载在设置旁。输入为描述、截图或两者。支持粘贴、拖入和文件选择，最多 6 张 PNG / JPEG，单张 8 MiB，合计 12 MiB，描述上限 4000 字符。

## 数据与隐私

- 首次有效提交在 PostgreSQL 同一事务内创建独立的 `feedback_inbox` 表和索引，保存原始文字、图片字节、处理状态。使用现有库的默认 schema，首次写入须有建表权限。任务账本的 Alembic 版本不变。未提交的草稿仅保留在弹窗内。
- `/api/v1/user/feedback` 接受 POST JSON `{command,description,images}`。command 为 UUID，images 为原图 Base64 数组。相同设备、相同 command、相同内容返回同一 id，内容冲突返回 409。仅提交事务成功后展示回执。
- GET 同一路径分页读取历史，offset 默认 0，每页 20 条。GET `/{id}/images/{index}` 返回单张原图，序号从 0 开始。两者禁缓存。接口使用浏览器生成的随机 UUID v4 作为 X-Feedback-Device，请求头仅发送给控制面，数据库保存其摘要。沿用单用户 web 模式，浏览器隔离不代替账户鉴权。清除站点存储或换浏览器后无法用原标识查历史。
- 云模式 `cloud` 与 `intranet-http` 的已认证主人浏览器只开放三条精确路由：`GET /api/v1/user/feedback`、`POST /api/v1/user/feedback`、`GET /api/v1/user/feedback/<id>/images/<0..5>`。沿用现有主人鉴权和 X-Feedback-Device 隔离，不扩大其他路由。
- 不自动附加会话、日志、文件路径、机器信息。已知凭据模式会触发描述拒收。截图须在发送前自行遮挡敏感信息。原始数据保存在本地，备份、访问和清理随本地数据库管理。
- 发布关闭时，后台可调用现有 Magpie 的 `workbuddy/hy4std` 整理。目录明确声明图像输入时才传图，否则仅处理描述，仅图时记录待人工查看。模型无工具、无历史上下文，整理结果单独存放，按待核实内容展示。模拟环境禁止调用真实模型。
- 发布开启时，GitHub Issue 是反馈交付的耐久消费面。没有 analysis 的新反馈不等待模型，直接创建只含隐藏 marker、用户原文、本地编号和图片数量的 Issue；已有 analysis 仍按原格式整理。发布前继续执行凭据扫描和私有仓库校验。

## GitHub 私库

默认不发布。启用前单独确认目的仓库及要同步的本地积压反馈。开发或 `AppSettings.from_env` 进程可显式设置以下两项；正式服务不使用进程环境，而由受保护的安装配置接入 `AppSettings.feedback_repository` 与 `feedback_publish`。

```sh
export PIVOT_FEEDBACK_REPOSITORY=Frankly666/pivot2-feedback
export PIVOT_FEEDBACK_PUBLISH=1
```

正式首装显式追加 `--feedback-repository OWNER/REPO`，仅非空且符合 GitHub owner/repo 语法时启用。安装器将其持久化到受保护安装配置（`installation.json`），服务读取后设置 `feedback_repository` 和 `feedback_publish`；普通网页热更新保留该配置，不改变更新基础、数据或自动恢复规则。未提供时继续保持不发布。

只允许 GitHub.com 上名称匹配、未归档、启用 Issues 的私有仓库。首次发布尝试前锁定目的仓库，换仓库不会转发已绑定记录。GitHub 仅收到用户原文、已有整理字段、反馈编号和原图数量。图片保存在本地，可在原浏览器的「我的反馈」展开查看。无自动截图上传到仓库或图床。

安装器不在命令行接收令牌，也不把令牌或凭据写入仓库、安装配置或反馈记录。服务进程清空环境后使用 `PATH=/usr/local/libexec/pivot2-v1:<安装根>/runtime/bin:/usr/bin:/bin`，优先使用安装器在该受信目录提供的固定 `gh`，其余环境保持既有专用账号与实例 `state/home`（含 `XDG_CONFIG_HOME`）边界。管理员须以服务账号在该受保护 HOME/XDG 下完成 `gh` 授权；`gh api` 只使用这份服务账号登录态，安装器不代为登录、不传入或复用 root 的 `gh` 配置，令牌不进入命令行或仓库。

## 处理和恢复

1. 保存后为「待处理」。独立后台循环领取到期记录，使用 5 分钟租约和逐次令牌，超时或进程退出后可以重新领取。发布关闭时完成 AI 整理后保留本地积压；发布开启时领取即锁定目的仓库，不会因 AI 失败或超时而阻塞 Issue 投递。异常后从 15 秒开始指数退避，最长一小时，日志仅记反馈编号和错误类型。
2. 发布开启且没有 analysis 时直接创建原始 Issue；已有 analysis 时按整理格式创建。创建前先查目的仓库所有状态的 Issue 隐藏标识，找不到才创建，以找回 GitHub 已接收但本地丢失响应的记录。跨系统无法保证绝对一次写入，不引入额外恢复阶段。
3. 在 Issue 加 `待验证` 或 `needs-verification` 标签后回流为「待验证」。完成关闭后为「已解决」。以未计划原因关闭不会认定为已解决。重新打开后按当前标签回流。
4. 同步后通常每 5 分钟检查一次，已解决每小时一次。历史页每 15 秒重新读取本地状态。关闭发布开关可暂停所有远端读写，保留原记录和关联。

## 开发自查

测试使用 tests/conftest.py 创建的临时 PostgreSQL。重点用例见 tests/test_feedback.py、tests/cloud_auth/test_cloud_entry.py、tests/install/test_source_intranet.py、tests/install/test_bootstrap.py 和 frontend/tests/feedback.test.ts，覆盖幂等、隔离、发布直投、模型输入、目的仓锁定、重试恢复、状态回流、文件限制和安装配置传递。独立验收另行执行。
