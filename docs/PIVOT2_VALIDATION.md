# Pivot2 验证索引

## 本地命令

| 验证 | 结果 |
| --- | --- |
| `./pivot doctor` | 通过，Darwin arm64、Python 3.12.16、Node 24.18.1、PostgreSQL 16.2 |
| `./pivot test backend` | 通过，2357 passed、23 skipped、356 subtests |
| `npm run typecheck` | 通过 |
| `npm test` | 通过，168 files、1239 tests |
| `npm run build` | 通过，entry size 门禁通过 |
| `./pivot test acceptance` | 通过 |
| `./pivot test touchstone` | 通过 |
| `./pivot test ruff` | 通过 |
| `./pivot test browser` | 3 项 skip，当前环境缺少 Playwright 模块 |
| `./pivot test shape` | 未通过，725 项违规，真实结构和 vendor 边界仍待重构 |

## 发布与证据

- `./pivot build` 已生成不可变 `production.tar`，版本和摘要写在 `.artifacts/release/<version>/production-release.json`。
- `./pivot release --check` 的历史只读结果、Worker 心跳和路由状态保存在 `.artifacts/release/`。正式发布前必须再次运行，因为正式槽可能已经变化。
- 本轮最终构建版本为 `2.0.20261220082720550591`，build/commit `dec243416b0ad7dbd7c246f4ea5138fe73d69460`，制品摘要为 `38593eb321ee303f4e79d707fd0706f244b45da4685bf9ec68fa7ecf043afacd`。已恢复 1 个有可靠备份的历史报告，仍有 1 个 81 字节报告缺口，因此发布演练继续在 artifact 完整性检查处安全停止，未切槽、重启或执行真实回滚。
- 真实浏览器审计证据位于 `visual-audit/full-interaction-2026-12-20/`。其中的失败项必须在新槽独立复测后才能关闭。
- 不把 ticket、Cookie、密钥、正式业务原文和未脱敏网络响应复制到交付材料。

## 速度和规模

本轮保留原基线口径。没有足够同负载样本证明 100 倍加速，也没有达到代码减半。当前可确认的改善是统一入口、锁定依赖、Mac 隔离栈、增量测试分组、不可变发布槽和更早的 artifact 完整性失败。正式交付报告必须继续给出基线与当前的实际数字。
