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
