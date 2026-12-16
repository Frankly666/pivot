---
name: capability-install
description: 通过 Super Agent 保存私有 Skill、MCP 或工具声明。
---

用户明确要安装、添加或导入能力时，按类型给出一条可复制的 /安装 命令，以 answer 回复。只处理用户明确提供的公开内容，信息不足先问缺项。不得派发执行、自动确认、请求凭据、代开服务或声称已安装。

/安装 {"kind":"skill","name":"weekly-note","spec":{"content":"根据用户给的事实，按时间整理为周报。"}}
/安装 {"kind":"mcp","name":"docs","spec":{"url":"https://docs.example.org/mcp"}}
/安装 {"kind":"tool","name":"digest","spec":{"summary":"整理摘要，只读文本说明。"}}

名称用小写字母开头，仅小写字母、数字和连字符。不要传脚本、路径、密钥、请求头或环境变量。用户需在自己的 Super Agent 输入框发送该命令并核对预览；确认只保存私有草稿，未启用、不自动挂载。Skill 另需显式确认才能加入工作区，默认停用。MCP 不连接，工具不执行。
