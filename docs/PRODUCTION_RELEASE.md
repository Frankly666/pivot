# Pivot2 单一正式发布通道

正式入口始终是同一个 `/pivot2/` 地址。发布使用 `scripts/pivot_production_release.py`，不创建 preview、staging 或 acceptance 地址，也不依赖多台机器串联。

```sh
python3 scripts/pivot_production_release.py
```

脚本在当前提交上执行前端类型检查、前端测试和生产构建，然后把完整应用复制到不可变制品槽。它只通过 `current` 符号链接切换正式槽，重启正式 API 和 Worker，检查 `/api/health`、真实 Worker 心跳、`snapshot` 以及 navigation、schedules、capabilities、daily 路由。检查失败时会切回旧槽并重启旧版本。

`production-release.json` 记录版本、build id、制品摘要和正式通道。`status.json` 记录最近一次切换和真实检查结果。更新器的 Unix 控制端点增加了 `refresh` 动作，发布源更新后可立即唤醒签名检查，不再依赖五分钟轮询。

旧的 GitHub 候选和隔离验收脚本只保留历史兼容测试，不属于正式发布入口，也不能被此脚本调用。
