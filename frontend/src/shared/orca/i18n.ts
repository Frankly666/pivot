import i18next, { type TOptions } from 'i18next'

const zhResources = {
  components: {
    'native-chat': {
      composer: { moreControls: '更多聊天控件' },
      jumpToLatest: '跳到最新消息',
      reasoning: '推理',
      status: { workedFor: '工作了 {{value0}}', toggleDetails: '切换回合详情' },
      subagents: { close: '关闭', mainAgent: '主智能体', path: '子智能体路径' },
      thought: '已思考',
      thoughtForDuration: '思考了 {{duration}}',
      transcriptLabel: '对话',
      tool: {
        callCount_other: '{{count}} 次工具调用',
        runRead_other: '已读取 {{count}} 个文件', runSearch_other: '已搜索 {{count}} 次',
        runListFiles_other: '已列出 {{count}} 个目录', runCommand_other: '已运行 {{count}} 条命令',
        runFileChange_other: '已编辑 {{count}} 个文件', runWebSearch_other: '已搜索网页 {{count}} 次',
        runBrowser_other: '已使用浏览器 {{count}} 次', runIntegration_other: '已使用 {{count}} 个集成',
        runAgent_other: '已运行 {{count}} 个智能体', runPlan_other: '已更新计划 {{count}} 次',
        runTool_other: '已使用 {{count}} 个工具',
        runLiveRead_other: '正在读取 {{count}} 个文件', runLiveSearch_other: '正在进行 {{count}} 次搜索',
        runLiveListFiles_other: '正在列出 {{count}} 个目录', runLiveCommand_other: '正在运行 {{count}} 条命令',
        runLiveFileChange_other: '正在编辑 {{count}} 个文件', runLiveWebSearch_other: '正在进行 {{count}} 次网页搜索',
        runLiveBrowser_other: '正在使用浏览器（{{count}} 次）', runLiveIntegration_other: '正在使用 {{count}} 个集成',
        runLiveAgent_other: '正在运行 {{count}} 个智能体', runLivePlan_other: '正在进行 {{count}} 次计划更新',
        runLiveTool_other: '正在使用 {{count}} 个工具',
        runBrowserOne: '使用了浏览器', runPlanOne: '更新了计划',
        runLiveBrowserOne: '正在使用浏览器', runLivePlanOne: '更新计划',
        runPair: '{{value0}} 和 {{value1}}', runList: '{{value0}}、{{value1}}', runListSeparator: '、',
      },
      workerDock: {
        agent: '智能体', worker: '工作者', workersRegion: '工作者',
        coordinator: '等待协调者', starting: '正在启动', stopping: '正在停止…', running: '运行中', idle: '空闲',
        saving: '正在保存结果…', failed: '失败', unexpected: '意外停止',
        unavailableState: '状态不可用', needsYou: '等待你处理',
        failedCount: '{{count}} 个失败', needsYouCount: '{{count}} 个需要你', runningCount: '{{count}} 个运行中',
        chipLabel: '{{label}}，最新：{{title}}',
        workerCount_other: '{{count}} 个工作者', subagentCount_other: '{{count}} 个子智能体',
        backgroundCommandCount_other: '{{count}} 个后台命令', commandCount_other: '{{count}} 个命令',
        mixedCount: '{{workers}} · {{commands}}', mixedCountSpoken: '{{workers}}，{{commands}}',
      },
    },
  },
} as const

export const i18n = i18next.createInstance()
void i18n.init({
  lng: 'zh', fallbackLng: 'zh', load: 'currentOnly',
  resources: { zh: { translation: zhResources } },
  interpolation: { escapeValue: false }, returnEmptyString: false,
})

export function translate(key: string, fallback: string, options?: TOptions): string {
  return i18n.t(key, { defaultValue: fallback, ...options })
}
