# pivot 收口与快速上线规划

目标：在现有能跑的底子上收拢目录、打通“改 → 验 → 发”闭环、砍掉冗余并真实提速，不推倒重写。完成后归档本文件。

## 阶段 A · 底座收口
- [x] 核清各副本独有改动，迁出完全独立的 `~/pivot` 仓库（基于 `e8805099`）并保留 `0600` 发布配置。
- [x] 落地 `AGENTS.md`（替代旧 `Agent.md`）、修补 `.gitignore` 并写定本规划。
- [x] 停掉 `pivot-unified` 本地服务（`8441` / `4174` / `4175` / Postgres），拷贝迁入 `.artifacts/dev/pg`（46M）。
- [x] 将 68 份零引用旧文档归档至 `docs/archive/`。
- [x] 将 GitHub `Frankly666/pivot-agent-console` 改名为 `Frankly666/pivot`（保持 `PUBLIC`），同步 `~/pivot` `origin`，并将 `main` 快进推送至最新收口版本。
- [ ] 待拍板：删除或移走 `~/pivot2-codex/`（约 20G）和家目录外 11 个无 `.git` 旧副本。

## 阶段 B · 打通闭环与快速上线
- [x] 开发体验：增加 `./pivot logs` 与 `./pivot check`，重启保留本地登录 Cookie（`.artifacts/dev/dev-session.json`，`0600`），报错不再被笼统吞掉；更新 `README.md` 指向统一 `./pivot` 入口。
- [x] 快门禁与防反弹：`ruff` 补上 `scripts/` 和 `install/`；`./pivot test all` 去掉重复测试；`check_shape.py` 跳过 `vendor/` 并冻结 321 条自有债为棘轮基线；启用 `.githooks/pre-commit`。
- [x] 真验证：打通真实 Playwright 无头浏览器冒烟（自动探测本机 Chromium）；修复 `main.py` CSP 缺分号并对齐 `deploy/pivot2-live.inc`。
- [x] 部署脚本升级：`pivot_production_release.py` 不再吞报错、支持 APFS 秒级复用 `node_modules`、`--skip-tests` 与 `--rollback`；`deploy/production.py` 支持 `known-artifact-gaps.json` 告警放行历史已知缺口（新增缺口仍拦截）并在 `status.json` 记录 `previous`。
- [x] 已完成 CVM 正式发版（`bed71e98`，`0003` → `0004` 迁移 + 5 组高频索引 + 回滚演练 `--drill` 通过），修复旧 `8441` 优雅停机卡死问题（15s `SIGTERM` 后升级 `SIGKILL`）；Mac 本地与 CVM 线上均已通过 Ego Lite 实际交互验收。

## 阶段 C · 瘦身与真实提速
- [x] 修掉 `pyproject.toml` 漏掉 `pivot_cloud*` 与重复依赖；从 git 索引移出 `visual-audit/`（536 文件 / 34.96 MB）。
- [x] 再砍 322 个零引用/上游测试垃圾：删除 11 个自有死文件、2 个 `transport.ts` 死方法、309 个仅被上游 Orca 测试引用的 vendor 文件（约 1.11 MiB / 31k 行）；修复 `desktop-palette.css` 两处 dormant bug；`done.sh` 去掉重复跑 `check_shape.py`/`ruff`。
- [x] 后端与前端优化：Worker 长轮询改事件唤醒 + `FileResponse` 流式下载；修复 5 处高频 N+1/重复查库；`main.py` `_expire_loop` 补齐异常日志；`TaskDrawerFrame` 与 `OrcaComposer` 的 DOM 测量合批进 `rAF`；`check-entry-size.mjs` 增加懒加载 CSS 检查。
- [x] 补 `0004_perf_indexes.py` 迁移与 `schema.py` 索引（5 组高频索引：`idempotency(scope, created_at)`、`jobs(state, lease_until)`、`gates(state, expires_at)`、`events(job_id)`、`events(ingested_at)`），同步更新全部 `"0003"` 校验点与测试。
- [x] 退役 24 个仅被测试引用的旧组件与 119 个死 `vendor/multica` 文件，卸载 `multica-tailwind-merge`，删除 5 份全旧单测并解耦 17 份混测与 3 份 Python 测；删掉无代码引用的旧包装脚本 `scripts/local-stack.sh`、`deploy/local_workbench.py`、`deploy/start-local-workbench.sh`；重写 `orca-tailwind-generate.mjs` 并重生成 `orca-native-chat.chat.css`（1,304 KB → 76 KB，懒加载 `OrcaComposer` CSS 124.7 KiB → 31.4 KiB gz）。
- [x] 清理 11 个首屏 CSS 文件中的安全死 `F5` 规则（`-72.3 KB` 源码 / 首屏 CSS `115.3 KiB` → `107.1 KiB gz`，余量扩大至 `12.9 KiB`）；棘轮基线 `442` → `190`。
- [x] `deploy/production.py` 支持受控 `0003` → `0004` 幂等迁移（锁定 `0004_perf_indexes.py` 摘要、失败自动回滚、`0003` 旧槽兼容 `0004` 索引）并修补 `known-artifact-gaps.json` 权限与 dangling symlink 校验；Mac 本地 `./pivot dev` 已升至 `0004` 并通过 6 视图真无头浏览器与重启 Cookie 持久化验收。
- [ ] 后续按需：解耦 CI 后归档 `pivot_release_flow.py` / `pivot_github_native_release.py` / `pivot_release.py`；清理剩余被旧 CSS 单测锁住的 `dialogue-motion.css`、`mission.css` 与 `board-motion.css` 尾项；紧缩 `deploy/production.py` `COMPATIBLE_SCHEMAS` 回 `("0004",)`；拆减超长模块与 `/pivot2/` 残留名。
