# Pivot 独立商城 Hub（Registry v1）

服务使用 Python 3.12 标准库，种子目录初始为空。正式目录由 `HUB_DATA_DIR` 指定，默认在 `/srv/pivot-market-hub/catalog`。Hub 可独立运行，无需连接 Pivot 数据库。

## 读取目录

| 请求 | 返回内容 |
| --- | --- |
| `GET /` 或 `GET /v1/health` | 服务状态、条目数和当前 ETag |
| `GET /v1/index.json` | Registry v1 完整索引。带上 `If-None-Match` 可获得 `304` |
| `GET /v1/search?q=&kind=&category=` | 按关键词、类型和分类检索 |
| `GET /v1/items/{slug}` | 单个条目 |
| `GET /v1/raw/{kind}/{slug}/{file}` | 条目内的公开文件，包括插件内的嵌套文本文件 |

## 发布和撤回

两种写操作都使用 HTTPS 和 `Authorization: Bearer <token>` 请求头。服务按以下顺序读取密钥，每次请求读取当前值。缺失或空白的值会跳到下一项。

1. systemd 凭据文件 `$CREDENTIALS_DIRECTORY/publish_key`。
2. `HUB_PUBLISH_TOKEN_FILE` 指向的文件。服务单元默认使用 `/etc/pivot-market-hub/publish.key`。
3. 环境变量 `HUB_PUBLISH_TOKEN`。

所有值均为空时，写请求返回 `403 publish_disabled`。已配置密钥时，缺失凭据或认证失败返回 `401 unauthorized`。文件权限错误会关闭发布。通过浏览器调用时，`OPTIONS` 允许 `Authorization` 和 `Content-Type` 请求头。

`POST /v1/publish` 接收 JSON 对象，创建或替换同类型、同 slug 的条目。必填字段为 `kind`、`slug` 及下表中对应类型的内容。slug 为 2–40 个字符，以小写英文字母开头，后续可用小写字母、数字和连字符。

| kind | 内容字段 | 入库位置 |
| --- | --- | --- |
| `skill` | `content` 为非空 Markdown 文本 | `skills/{slug}/SKILL.md` |
| `mcp` | `mcp` 或 `mcpServers` 为非空对象 | `mcps/{slug}/manifest.json` |
| `plugin` | `plugin_yaml` 为对象或受支持的 YAML 文本。要求 `apiVersion` 等于 `pivot.plugin/v1` 且 `name` 等于 slug。可附 `files` 对象，将相对路径映射到文件文本 | `plugins/{slug}/plugin.yaml` 及附带文件 |

可选元数据包括 `name`、`version`、`publisher`、`category`、`summary`、`access_tier` 和字符串数组 `permissions`。Hub 将条目元数据写入 `.meta/{kind}/{slug}.json`，并在读取索引时合并。插件清单以确定性的 JSON 格式写出，可由 YAML 1.2 解析。复杂 YAML 清单可先解析为对象再提交。

成功发布返回 `201` 和 `{"ok":true,"item":...}`，目录立即可见。请求体和序列化后条目文件的总大小各限 1 MiB。文件名必须是相对路径，不能包含隐藏路径段、上级目录或 Python 文件，也不能覆盖根目录下的 `plugin.yaml`。

`DELETE /v1/items/{kind}/{slug}` 同时移除条目和元数据，返回 `200` 和 `{"ok":true,"kind":...,"slug":...,"deleted":true}`。重复撤回返回 `deleted:false`。服务拒绝通过符号链接读写目录。

## 部署和迁移

将 `server.py` 和 `hub_store.py` 一同安装到 `/opt/pivot-market-hub/`。创建系统账户和组 `pivot-hub`，建立 `/etc/pivot-market-hub/` 和 `/srv/pivot-market-hub/catalog/`，授予该账户对目录数据的读写权限。`HUB_DATA_DIR` 应使用实际目录路径，各级目录均不能是符号链接。启用发布时，可将密钥放在由 `pivot-hub` 持有、权限为 `0600` 的密钥文件中。将凭据保存在目录数据之外。

安装附带的 systemd 单元，设置 `HUB_PUBLIC_BASE` 为访问者使用的 HTTPS 前缀，并在 Nginx 中加载 `nginx-market-hub.conf`。服务默认在 `127.0.0.1:18790` 监听，可用 `HUB_BIND` 和 `HUB_PORT` 配置。运行 `systemctl daemon-reload` 和 `systemctl enable --now pivot-market-hub`，再运行 `nginx -t` 和 `systemctl reload nginx`。

迁移时同步程序和完整目录数据（含 `.meta/`），在新机器单独配置凭据，将 Pivot 中的目录源指向新地址的 `/v1/index.json`。也可在磁盘上维护上述条目文件，或使用 `extra-index.json` 合并外部索引，修改会在下一次读取时生效。
