/* P0 dialog-orca · Orca's `native-chat-tool-run-label.ts` clause/pair/list words,
 * wired to Pivot2's in-memory Orca i18n instance instead of Orca Electron's
 * `getIntlLocale`. Copy, plural keys and join order are Orca's own zh catalog. */
import { translate } from '@/i18n/orca-i18n-pivot'
import {
  nativeChatToolRunSentence as sharedSentence,
  type NativeChatToolRunSentenceWords,
} from '../../vendor/orca/src/shared/native-chat/tools/native-chat-tool-run-sentence'
import type { NativeChatBlock } from '../../vendor/orca/src/shared/native-chat/native-chat-types'

const CATEGORY_KEYS: Readonly<Record<string, string>> = {
  read: 'runRead', search: 'runSearch', listFiles: 'runListFiles', unknown: 'runCommand',
  fileChange: 'runFileChange', webSearch: 'runWebSearch', browser: 'runBrowser',
  mcpToolCall: 'runIntegration', subAgentActivity: 'runAgent', todoList: 'runPlan', other: 'runTool',
}
const CATEGORY_ONES: Readonly<Record<string, string>> = {
  browser: 'runBrowserOne', todoList: 'runPlanOne',
}
const CATEGORY_LIVE_KEYS: Readonly<Record<string, string>> = {
  read: 'runLiveRead', search: 'runLiveSearch', listFiles: 'runLiveListFiles', unknown: 'runLiveCommand',
  fileChange: 'runLiveFileChange', webSearch: 'runLiveWebSearch', browser: 'runLiveBrowser',
  mcpToolCall: 'runLiveIntegration', subAgentActivity: 'runLiveAgent', todoList: 'runLivePlan', other: 'runLiveTool',
}
const CATEGORY_LIVE_ONES: Readonly<Record<string, string>> = { browser: 'runLiveBrowserOne', todoList: 'runLivePlanOne' }
/** Orca's `nativeChatToolRunClause` (clause / liveClause) wired to the zh
 * catalog in memory; settled and live shapes are Orca's own keys. */
const clause = (category: string, count: number, live: boolean): string => {
  const one = (live ? CATEGORY_LIVE_ONES : CATEGORY_ONES)[category]
  const key = live
    ? `components.native-chat.tool.${CATEGORY_LIVE_KEYS[category] ?? 'runLiveTool'}`
    : `components.native-chat.tool.${CATEGORY_KEYS[category] ?? 'runTool'}`
  if (count === 1 && one) return translate(`components.native-chat.tool.${one}`, 'Used 1 tool')
  const fallback = count === 1 ? 'Used 1 tool' : `Used ${count} tools`
  return translate(key, fallback, { count })
}

const WORDS: NativeChatToolRunSentenceWords = {
  clause,
  pair: (first, second) => translate('components.native-chat.tool.runPair', '{{value0}} and {{value1}}', { value0: first, value1: second }),
  list: (leading, last) => translate('components.native-chat.tool.runList', '{{value0}}, and {{value1}}', {
    value0: leading.join(translate('components.native-chat.tool.runListSeparator', ', ')),
    value1: last,
  }),
  continuation: (clauseText) => clauseText,
}

export function nativeChatToolRunSentence(
  blocks: readonly NativeChatBlock[],
  { live = false }: { live?: boolean },
): string | null {
  return sharedSentence(blocks, { live }, WORDS)
}
