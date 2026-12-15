# Pivot · Linux 体验版安装

本页适用于已单独取得的 Linux x86_64 体验包。**公开仓的 `install.sh` 不是这份体验包的安装入口。** GitHub Releases 目前未提供该包；请使用已发给你的原始下载，不要从第三方镜像取包。

## 准备

- 一台你独占的 Linux x86_64 机器（已用 Debian 13 实测）。本版不支持 Mac 安装或从另一台机器直接访问。
- Python 3.12，含 `venv` 和 `pip`；PostgreSQL 16 的 `initdb` 和 `postgres`（在 PATH 或 Debian 标准安装位置）。
- 首次启动需要访问 PyPI，端口 18771–18774 需空闲。

## 解压并启动

把下载的文件放入空目录。若文件名末尾带 `(1)`，先改回 `Pivot2-Linux-x86_64-preview.tar.gz`。使用普通用户运行，不要使用 sudo：

```bash
tar -xzf Pivot2-Linux-x86_64-preview.tar.gz && cd Pivot2 && python3.12 -I -B deploy/preview.py
```

按提示设置本机密码，保持终端打开；用**同一台 Linux 机器**的浏览器打开 `http://127.0.0.1:18771/pivot2/`，用刚设置的密码登录。不要把端口转发到其他机器，也不要用于共享主机。

## 接通模型和工作机

1. 左下角打开 **Magpie → Providers**，登录供应商。回到 **设置 → 执行器与模型**，刷新并选择可用模型。
2. 在 **接入工作机** 检查 Claude Code。未安装时点 **查看安装指引**。配置后发一条只读任务并核对回执；显示在线仅说明收到工作机上报，不等于已完成任务。本版不开放编程项目。

## 停止与重启

按 Ctrl+C 停止。重启在原 `Pivot2` 目录重跑 Python 命令；不要覆盖或分享 `private-data/`。配置保留，但浏览器需重新登录。本版不安装系统服务，也不自动更新。
