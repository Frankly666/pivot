# pivot

## 日常开发与检查

唯一正式目录是 `~/pivot`，统一入口是 `./pivot`：

```sh
./pivot doctor        # 检查环境、端口和数据库
./pivot dev --open    # 启动本地开发服务并打开浏览器登录
./pivot logs -f       # 查看合并后的本地服务日志
./pivot check         # 30 秒内快门禁：ruff + shape 棘轮 + typecheck + frontend 单测
./pivot test all      # 全量验证（不再重复跑 acceptance/touchstone/browser）
./pivot test browser  # 自动调用本机 Playwright/Chromium 跑真实浏览器冒烟
./pivot stop          # 停止本地服务
```

## 首次部署

在 Linux x86_64、systemd 空主机上，从[最新正式版](https://github.com/Frankly666/pivot-agent-console/releases/latest)复制安装命令，填入已批准的主人专用内网地址。安装器核验版本、准备依赖、启动服务并接入网页更新，默认安装到 `/srv/pivot`。

此分支的内网版通过主人专用的加密通道和本机专用账号接入 Unix 套接字。打开 `/pivot2/` 后按引导确认主人身份，自行设定访问密码或仅信任当前浏览器。安装不会改 DNS、共享网关或既有数据库。详见[部署和入口](packaging/install/README.md)。仓库中的 `install.sh` 只用于开发。

## 像桌面应用一样打开

登录已部署的 `/pivot2/`，打开「设置 → 外观 → Pivot 独立窗口」。

- 临时使用时，点**「在独立窗口打开」**。内网 HTTP 入口也能使用，浏览器可能保留地址栏或改用新标签页。
- 想固定到桌面时，在 HTTPS 或本机地址上点**「安装 Pivot」**。若浏览器未提供安装入口，请看「安装说明」。在 macOS 14 或更高版本中，也可以从 [Safari 的「文件」菜单添加到程序坞](https://support.apple.com/zh-cn/104996)。

应用图标始终打开原服务的 `/pivot2/`。独立窗口可能需要重新登录，使用时仍需连接服务。只信任单个浏览器时，在独立应用里重新配对会撤销旧授权。桌面底栏显示连接、在线 Worker 和主脑默认模型，模型与 Worker 入口可打开「执行器与模型」。单个任务的模型可能不同。

## 网页更新

工作台提示有新版时，打开更新面板，点击一次「更新并重启」。服务短暂重启，继续使用原网址、数据库、配置和私有文件。已有实例不要重跑首装。从旧认证切换到本分支涉及基础组件变更，请先阅读[迁移与恢复](packaging/install/README.md)。旧版首次更新前可[检查一次重启权限](packaging/install/AGENT-INSTALL.md#已装实例的一次性权限修复)。若提示基础不兼容，参见[迁移说明](packaging/release/GITHUB-NATIVE.md)。

独立窗口沿用同一条更新流程，服务恢复后刷新或重开窗口即可加载新版本。无需在每台设备上拉取源码或重装图标。清单和图标随 `frontend/dist/assets/` 一起交付，应用没有离线数据缓存。

## 维护者

旧的 GitHub 标签发布链（`scripts/pivot_release_flow.py release ...`）已停用。当前统一使用：

```sh
./pivot build                       # 本地构建可复现发布包（复用已校验 node_modules）
./pivot release --check             # 只读预检线上槽位
./pivot release                     # 发布已提交 HEAD 到线上槽位（失败打印脱敏报错）
./pivot release --skip-tests        # 刚跑过 ./pivot test all 后快速发布
./pivot release --rollback          # 一键回滚到上一个槽位
```
