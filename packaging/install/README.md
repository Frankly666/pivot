# 部署 Pivot

1. 准备 Linux x86_64、systemd 空主机，备好 Python 3.11+、curl 和 sudo，确认已批准的主人专用内网 HTTP 域名。
2. 从[最新不可变正式版](https://github.com/Frankly666/pivot-agent-console/releases/latest)复制安装命令，填入该地址。命令固定对应提交、源码树和引导器摘要。正式安装已包含主机和发行检查，无需先下载整包做预检。
3. 将经过认证的入口接到 `/run/pivot2-v1/owner.sock`，使用专用 `pivot2-ingress` 身份。核实未登录访问被拒，再打开原地址下的 `/pivot2/`。模型和 Worker 需另行绑定。

安装器自动准备 Python 3.12、PostgreSQL 16、Magpie、服务账号和更新服务。已有实例请在工作台点击「更新并重启」。自定义路径、GitHub 只读认证及单独检查主机的方法见[安装技术说明](AGENT-INSTALL.md)。
