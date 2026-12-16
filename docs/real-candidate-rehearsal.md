# 真实产品首装演练

**结果：隔离环境通过，未正式发布。** 演练使用公开工作分支代码、真实双构建前端和锁定 Python 依赖。外部 GitHub API/CDN 响应与发行签名为测试夹具，不使用正式密钥。

| 项 | 验收值 |
| --- | --- |
| 产品提交 | `969e70b4d6d00ef8132c4b3c2486a4186ec58f95` |
| 产品 tree | `42e248df835d7962f3beeab9ec1200a1c29c9a9a` |
| 前端 subtree | `67f7f50a1e320b4768aebb6658181a00cefa90d1` |
| 未签制品 SHA-256 | `707ed147a54dd043a8758581df7598ad85d46c5cfe151f35b3e2676c3a8e24ea`；1,832,960 字节，77 个文件（45 个 Python、3 个清单侧件、29 个前端文件，包含 25 个编译产物及 4 个 notices） |
| 未签清单 SHA-256 | `cf476fb5e59c63eba6ee3463f8eed4c1c283cfc8ae7d2363822b398d73c20327` |
| 基础环境清单 SHA-256 | `cd73427cfed85767eb40707eb2614aa24d685658bd7b6790b007f8df4cb050e8` |
| 前端文件集 | 两次构建各 25 文件，排序 SHA 清单的 SHA-256 为 `b897f8ebde55281a060051193f3f6e5565447eaf46564dc5a04af2d44dc5297d` |
| HTML SHA-256 | `50f3fbd793db9a54fe10f79471103158ee38abf23ab85178749eb9db04f7bb41` |
| HTML 实际入口 | `/pivot2/assets/index-fk-w6_w2.js`，SHA-256 `c6779d8cf943c331141df0b7a3d02629b8d69d07ab402e68a2ab5a4cb4295d88` |

真实运行：离线按哈希锁装 34 个 Linux/Python 3.12 wheel，新建本机 SCRAM PostgreSQL、运行 Alembic 迁移，由可信启动器启动 Uvicorn。Chrome for Testing 159 使用新浏览器上下文访问工作台；应用自然请求快照 API，HTML、模块入口和 CSS 的实际响应字节与签名清单一致，设置可从默认「外观」切换到「安全与记忆」。确认 4 个内置插件、Worker 归档 13 个受信基础文件及响应摘要；未观察到同源静态文件失败或页面 JavaScript 异常。浏览器阻止外部 Google Fonts，未验其内网可用性。未提交用户数据、日志、浏览器资料、制品或测试密钥。

首跑停在验收脚本：它按「设置」定位实际名为「外观」的默认对话框。改成先等「外观」、再导航「安全与记忆」后，同一产品 SHA 和制品通过；没有更改界面或替换制品。系统 Chromium 包装器无实际程序，官方浏览器 CDN 返回 403，演练复用已验版本的独立 Chrome 二进制。

维护者复验使用 `tests/test_real_candidate_release.py`（用户的 AI 安装方式不变）。从对应产品提交运行 `python -m unittest discover -s tests -p test_real_candidate_release.py`，同时提供独立核对过的 `PIVOT_REAL_COMMIT`、`PIVOT_REAL_CANDIDATE_DIR`、`PIVOT_REAL_MANIFEST_SHA256`、`PIVOT_REAL_FOUNDATION_SHA256`、`PIVOT_REAL_PG_BIN`、`PIVOT_REAL_CHROME` 和测试侧的 Playwright。测试用临时 PostgreSQL、Web、独立测试签名和限制为本机的浏览器网络，不应在现役环境运行。

**未验证：** 正式签发及同仓 Release/频道、真实内网入口、Magpie 授权、真实 Worker 作业、网页确认后切换新版本。
