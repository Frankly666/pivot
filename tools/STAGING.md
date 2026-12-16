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
