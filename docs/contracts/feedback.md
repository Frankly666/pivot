# Pivot2 智能问题反馈中心

桌面端通过注册表挂载在设置旁。输入为描述、截图或两者。支持粘贴、拖入和文件选择，最多 6 张 PNG / JPEG，单张 8 MiB，合计 12 MiB，描述上限 4000 字符。

## 数据与隐私

- 首次有效提交在 PostgreSQL 同一事务内创建独立的 `feedback_inbox` 表和索引，保存原始文字、图片字节、处理状态。使用现有库的默认 schema，首次写入须有建表权限。任务账本的 Alembic 版本不变。未提交的草稿仅保留在弹窗内。
- `/api/v1/user/feedback` 接受 POST JSON `{command,description,images}`。command 为 UUID，images 为原图 Base64 数组。相同设备、相同 command、相同内容返回同一 id，内容冲突返回 409。仅提交事务成功后展示回执。
- GET 同一路径分页读取历史，offset 默认 0，每页 20 条。GET `/{id}/images/{index}` 返回单张原图，序号从 0 开始。两者禁缓存。接口使用浏览器生成的随机 UUID v4 作为 X-Feedback-Device，请求头仅发送给控制面，数据库保存其摘要。沿用单用户 web 模式，浏览器隔离不代替账户鉴权。清除站点存储或换浏览器后无法用原标识查历史。
- 云模式 `cloud` 与 `intranet-http` 的已认证主人浏览器只开放三条精确路由：`GET /api/v1/user/feedback`、`POST /api/v1/user/feedback`、`GET /api/v1/user/feedback/<id>/images/<0..5>`。沿用现有主人鉴权和 X-Feedback-Device 隔离，不扩大其他路由。
- 不自动附加会话、日志、文件路径、机器信息。已知凭据模式会触发描述拒收。截图须在发送前自行遮挡敏感信息。原始数据保存在本地，备份、访问和清理随本地数据库管理。
- 发布关闭时，后台可调用现有 Magpie 的 `workbuddy/hy4std` 整理。目录明确声明图像输入时才传图，否则仅处理描述，仅图时记录待人工查看。模型无工具、无历史上下文，整理结果单独存放，按待核实内容展示。模拟环境禁止调用真实模型。
- 分析独立于发布开关、GitHub 凭据和仓库绑定领取。新反馈先持久保存原文与截图，无论发布是否开启都先保存分析结果，成功保存后才允许进入发布阶段。模型有限次（3 次）失败后保存明确的「非模型整理（待核实）」摘要，仅依据原文与截图数量，不伪造模型结论。发布失败不会清空既有分析、不会把状态降回待处理，也不会重新运行分析。发布关闭时不得发生任何远端 GitHub 调用。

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

1. 业务状态保持 `pending`（待分析）、`processing`、`verifying`、`resolved` 四态。空 `analysis` 表示待分析；已有 `analysis` 且无 Issue 表示本地可处理。提交后立即返回原回执 ID；后台使用统一领取逻辑，`due` 只负责调度，到期才可领取，15 秒唤醒不会绕过退避到期时间；5 分钟租约与每次领取的唯一令牌表达所有权。`claim` 只选取 `lease IS NULL` 且 `due<=now()` 的行并加行锁，并发不会重复领取；`due` 到期不等于租约失效，不会被自动回收，也不能作为写回所有权依据。正常业务写回与租约收尾都严格匹配 `id + 原 lease`，旧令牌不能覆盖新代。领取前运行时先生成并持有本次唯一 UUID token，`claim` 使用调用方 token（无参数调用保留默认生成兼容）。`claim` 在 `_tx` 获得 WriteFence 共享锁后、执行行更新前，对仅属于该 token 的固定命名空间/键执行 PostgreSQL 事务级 advisory lock（`pg_advisory_xact_lock(hashtextextended(...))`），该锁持有到原 claim 事务提交或回滚。清理统一调用原子 `release_claim(token)`：在同一 `_tx` 中先获取同一 token 的 advisory xact lock，再按 `lease=token` 查找原行（`FOR UPDATE`），找到则按 `id + 原 token` 仅清租约并返回 1，确认无行返回 0；锁顺序固定为 `_tx` 的 WriteFence 共享锁在前、token advisory lock 在后。清理事务获得锁即可证明原 claim 事务已经结束，空结果才可安全收敛；清理不得拆成查行与清租两次事务，不得按 `due`、仓库或最新代清租，严禁改写 `analysis`、`status`、`failures`、`destination`、`post_uncertain`、`issue`，不得重新领取或 POST，DB 异常继续重试同一原子清理直到成功返回 0/1。claim 抛异常、等待取消或超时后线程迟到返回 job/抛错等任何已领取但不再处理的 job 都保留原 token，并进入同一受门禁的 token 清理任务；清理任务未终止（含 DB 错误重试期间）时 `_claim` 返回 None，不得领取另一行，正常业务分析/发布的活工作并发策略保持原样。正常返回沿用原 `id + lease` 流程，明确返回空才表示本轮未领取。持有者只有在已证明本轮分析流、传输线程/子进程及仍存活的后台任务全部结束后，才可按原 `id + lease` 仅清租约；只有受跟踪流存在 `aclose` 且其正常成功完成才算流已结束，任一 `aclose` 报错、被取消、未正常完成，或迭代器缺少 `aclose`，都属于「结束未证明」，此后不得 finish 清租、仅清租约、自动完成回调清租或启动后台清理，即使分析已产出结果、已降级 fallback、外层取消/超时或任务后来结束，也必须保持原租约与全部业务字段不变，由 `SystemdHost.quiesce` 拒绝冻结；此代只能在进程或槽退出后保留阻塞，不得伪造恢复证明，仍活跃或挂起的关闭继续保留租约。即使 `due` 已过、发布停用或目的仓库已换，合法收尾也不得改变业务状态、`post_uncertain`、目的仓库或 `failures`。无法证明结束或进程崩溃留下的租约保持占用。发布开关关闭时只领取待分析记录，并保持零 GitHub 调用。
2. 分析成功后先持久写入 `analysis`，下一次领取才进入发布阶段。发布阶段才绑定目的仓库（`destination`），除非按仓库过滤，换仓库不会转发已绑定记录。发布失败保留分析和当前状态，只更新安全原因码与下次到期时间，不重新分析。
3. 发布开启时，带有 `analysis` 的记录按整理格式投递到私有仓库 Issue；已绑定 Issue 的只同步标签/关闭状态。发往 GitHub 前再次复验仓库为启用 Issues 的私有仓库；创建 POST 必须通过强制回调在短事务中按 `id + 原 lease + 原 destination` 持久标记 `post_uncertain=true`，且仅在允许启动外部调用的发布阶段执行（draining 时拒绝），回调缺失或未成功提交一律禁止 POST，传输层不自动重试创建。若 POST 超时、响应丢失或进程重启，在唯一核验原目的仓库原 marker 之前始终保留 `post_uncertain`，只分页查询目的仓库全部状态（含已关闭）Issue 精确对账：唯一命中才绑定并清除不确定态；远端不可见、空结果或命中多个时都保持待对账，绝不重复 POST。并发或令牌不匹配的租约无法取得标记，因此不会双发。
4. GitHub 故障按阶段处理并只保存安全原因码：认证故障 `github_auth` 与仓库故障 `github_repo` 暂停发布（较长延迟后重试）；限流 `github_rate_limit` 尊重来自 GitHub 结构化响应头的可信重试时间（`Retry-After` 或 `X-RateLimit-Reset`，有上限），无可用时间时使用退避；超时 `github_timeout` 使用有上限的指数退避加抖动；其他未知错误记为 `github_unknown`，不得伪装成未登录。模型降级记为 `analysis_fallback`，待对账记为 `reconcile_pending`。日志只记录反馈编号与错误类型；绝不保存或回传 stderr、响应头、令牌或任意原始文本。
5. 在 Issue 加 `待验证` 或 `needs-verification` 标签后回流为「待验证」。完成关闭后为「已解决」。以未计划原因关闭不会认定为已解决。重新打开后按当前标签回流。同步后通常每 5 分钟检查一次，已解决每小时一次。关闭发布开关可暂停所有远端读写，保留原记录和关联。
6. `ensure_inbox` 对已存在的旧表执行幂等增量升级：追加 `reason_code` 与 `post_uncertain boolean NOT NULL DEFAULT false`，不改变原文、截图、指纹、ID 或既有业务字段。旧表中未完成、`failures>0` 且 `analysis` 为空的记录清除旧退避并允许重新分析；若旧记录已绑定仓库且尚无 Issue，可能发生在 POST 的失败按不确定态标记，先对账再决定，不能未经核对重发。重复调用升级不会再次改写已完成回填的后续失败记录。
7. 历史接口只返回稳定安全字段：`reason_code`、`publish_stage`（`analysis` / `local` / `reconcile` / `published`）、`post_uncertain` 及既有状态字段。前端用固定中文文案映射原因码与阶段，未知值不展示原文或原始错误。历史页每 15 秒重新读取本地状态，但后台领取仍只按到期时间执行。

## 旧表升级与安全原因码

- `analysis` 为空：`publish_stage=analysis`；已有分析且无 Issue、未标记不确定：`local`；待对账：`reconcile`；已有 Issue：`published`。
- 安全原因码固定为 `analysis_fallback`、`github_auth`、`github_repo`、`github_rate_limit`、`github_timeout`、`github_unknown`、`reconcile_pending`。

## 开发自查

测试使用 tests/conftest.py 创建的临时 PostgreSQL。重点用例见 tests/test_feedback.py、tests/cloud_auth/test_cloud_entry.py、tests/install/test_source_intranet.py、tests/install/test_bootstrap.py 和 frontend/tests/feedback.test.ts，覆盖幂等、隔离、分析先行、模型降级、发布直投、目的仓锁定、原因码与退避、并发/过期租约、丢响应与重启对账、旧表 13 条形状可重入回填、文件限制和安装配置传递。独立验收另行执行。
