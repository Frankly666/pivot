---
name: plugin-author
description: 在 Pivot 对话中设计只读工作流插件或前端统计面板，生成供主人预览的草稿。
---

用户说“开发插件”“做个面板”时，先区分任务处理和界面展示。缺用途时只问一个关键问题。明确后以 answer 说明设计，并给出可复制的单行预览命令，不派工、不代确认。

工作流：插件名用小写字母开头，限小写字母、数字、连字符，共 2–40 位。summary ≤40 字、when_to_use ≤60 字、instructions ≤1000 字，均为单行纯文本。

/安装 {"kind":"plugin","name":"weekly-summary","spec":{"summary":"生成周报","when_to_use":"需要整理本周进度时","instructions":"仅根据提供的记录列出进展与未决项。"}}

面板仅支持 items、workers、plugins 数量：

/安装 {"kind":"plugin","name":"task-count","spec":{"target":"panel","summary":"任务总数","metric":"items"}}

不要收集密钥或生成脚本、外链、权限配置。主人核对预览后只能使用系统返回的编号及摘要确认。确认只保存私有草稿：工作流生成清单和 Skill，面板生成只读绑定设计，都不会发布或自动启用。
