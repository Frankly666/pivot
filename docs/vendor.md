# 前端第三方源码

在完整仓库的 `frontend/` 下运行 `npm ci`、`npm run build` 和 `npm test`。构建只用锁文件和当前源码，支持浅克隆。测试还读取仓库根目录的内置技能样本。不要把其他工作树的 node_modules 软链过来。

## 定位和更新

`npm run --silent vendor:graph > /tmp/pivot-graph.json` 生成只读依赖图。modules 是 Vite 生产构建实际解析的模块和静态、动态边，app 是 TypeScript 从业务和 Pivot 测试入口找到的第三方依赖，withUpstreamTests 加入与被引用模块同名的上游测试及其依赖。CSS 内联导入、许可证、生成输入、通过文件名读取的资源需要另外核查。脚本不执行删除。

- Orca 来源为原移植提交 `5bf233e1` 标注的上游 `29a39828`。保留聊天、Markdown、主题、中文及英文最小词库、工具摘要、终端配色和 diff，以及它们依赖的共享类型和测试。Vite 的 @ 指向 renderer 源目录。动态主题和 Worker 由 @pierre/highlights 与 @pierre/diffs 提供，页面插件在 src/registry/plugins.ts 注册。原桌面 main、preload、其余 renderer 和未引用的 shared 已移除。
- `npm run orca:css` 需要本仓库完整历史。以 `5bf233e1` 的已限定作用域样式和 `3d30177c` 发布快照的选择器、主题变量为输入，用 Tailwind 4.3.5 重编译。完整输出与快照不一致会在写入前中止。仅保留首屏 critical 和聊天 chat 两份。当前 orca-native-chat.css 单独随聊天加载。更新上游时同时检查动态类、两个作用域和明暗主题。普通构建不会执行此命令。
- Multica 的移植历史见 `c906136b`、`73cdcf6c` 和各文件头。生产入口使用 multica-port.css 的六个子样式及 composer-focus，原抽屉、编辑器和操作测试仍使用适配层。clsx 2.1.1 和 tailwind-merge 2.6.1 改用内容一致的 npm 包，后者用别名与 Orca 的 3.x 共存。若有原始上游 CSS，可用 `python3 scripts/extractMulticaUtilities.py <CSS文件> <新目录>` 提取候选并比对。原始 Next 构建文件未随仓库提供，无法从头复验对方的 CSS 构建。当前已审核的 CSS 以 Git 为准。
- `npm run icons:refresh` 用 npm pack 取 @lobehub/icons 6.21.0，校验锁定的 SHA-512 后提取八个组件、局部样式、共享 Hook 和 MIT 许可证。这样可避免安装未使用的 UI peer 依赖。正常构建不下载图标。
- 基线未包含 Orca 和 Multica 项目根许可证，不能据此判断整体再分发授权。保留了已有的两个语法包许可文件、源文件声明和上游路径。

## 裁剪证据

在 `3d30177c` 与 `54388cee` 间，按 git ls-tree 统计 frontend/src/vendor 与 frontend/vendor，33,748 文件、191,917,059 字节变为 1,312 文件、7,124,124 字节。Orca 共 209 个生产模块，855 个业务及测试依赖，加入同名上游测试后 1,164 个文件，另有两份许可证。随无关源码移除的 3,923 个上游测试原先不在 Vitest 执行范围。全部 Pivot 测试保留，新增执行 81 份上游测试的 445 个用例。npm 锁中非根包从 842 降至 614，直接依赖从 38 生产及 8 开发变为 30 生产及 16 开发。

同一工作树裁剪前后 509 个生产制品文件、16,547,933 字节逐一校验一致。此结果仅适用于第三方裁剪，不含随后业务改动。完整导出 `23899230` 后在独立目录执行 npm ci、build 和 test，167 份测试、1,237 项通过。单次测量仅用于复现。现场记录位于 .artifacts/vendor/{before,after}/files.sha256、after/graph.json 及 after/final-*.log。
