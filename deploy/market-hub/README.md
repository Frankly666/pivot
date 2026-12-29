# Pivot 独立商城 Hub（Registry v1）

零耦合、可独立部署的 Skill / MCP / 插件商城服务端（仅依赖 Python 3.12 标准库，零外部 pip 依赖；有 PyYAML 时自动优先调用，无 PyYAML 时内置子集解析器），不读取 Pivot 数据库、不依赖 `pivot_*` 包、不共享进程。

## 标准接口
- `GET /v1/health`：健康检查与条目数、ETag
- `GET /v1/index.json`：Registry v1 完整目录（支持 `ETag` / `304` 与 `CORS: *`）
- `GET /v1/search?q=&kind=&category=`：按关键词/类型/分类检索
- `GET /v1/items/<slug>`：单个条目详情
- `GET /v1/raw/<kind>/<slug>/<file>`：原始文件直链（拒绝路径穿越与 `.py`）

## 热新增内容（免重启）
直接把文件放进 `/srv/pivot-market-hub/catalog/` 对应子目录，服务根据文件 mtime 自动刷新：
- Skill：`skills/<slug>/SKILL.md`
- MCP：`mcps/<slug>/manifest.json`
- 插件：`plugins/<slug>/plugin.yaml`（严格禁止 `.py`）
- 外部开源合并列表：`extra-index.json`

## 60 秒迁移到任意外网服务器
```bash
# 1. 打包当前代码与目录数据复制到新服务器
tar czf market-hub.tgz -C /opt pivot-market-hub -C /srv pivot-market-hub
scp market-hub.tgz user@new-server:/tmp/
# 2. 新服务器解压、安装 systemd 与 Nginx 片段
tar xzf /tmp/market-hub.tgz -C /
# 把 HUB_PUBLIC_BASE 改成新域名，挂载 nginx-market-hub.conf
systemctl enable --now pivot-market-hub && nginx -t && systemctl reload nginx
# 3. 在 Pivot「能力与插件商城 → 管理目录源」把 URL 指向 https://<new-domain>/market-hub/v1/index.json
```
