/* P0 dialog-orca · Orca's `native-chat-tool-run-label.ts` clause/pair/list words,
 * wired to Pivot2's in-memory Orca i18n instance instead of Orca Electron's
 * `getIntlLocale`. Copy, plural keys and join order are Orca's own zh catalog. */
import { translate } from '@/i18n/orca-i18n-pivot'
import {
  nativeChatToolRunSentence as sharedSentence,
  type NativeChatToolRunSentenceWords,
} from '../../vendor/orca/src/shared/native-chat/tools/native-chat-tool-run-sentence'
import type { NativeChatBlock } from '../../vendor/orca/src/shared/native-chat/native-chat-types'

const clause = (category: string, count: number, _live: boolean): string => {
  const key = `components.native-chat.tool.${({
    read: 'runRead', search: 'runSearch', listFiles: 'runListFiles', unknown: 'runCommand',
    fileChange: 'runFileChange', webSearch: 'runWebSearch', browser: 'runBrowser',
    mcpToolCall: 'runIntegration', subAgentActivity: 'runAgent', todoList: 'runTodo', other: 'runTool',
  } as Record<string, string>)[category] ?? 'runTool'}`
  const fallback = count === 1 ? 'Used 1 tool' : `Used ${count} tools`
  return translate(key, fallback, {
    count,
    defaultValue_one: category === 'browser' ? 'Used the browser' : fallback,
  })
}

const WORDS: NativeChatToolRunSentenceWords = {
  clause,
  pair: (first, second) => translate('components.native-chat.tool.runPair', '{{value0}} and {{value1}}', { value0: first, value1: second }),
  list: (leading, last) => translate('components.native-chat.tool.runList', '{{value0}}, and {{value1}}', { value0: leading.join(', '), value1: last }),
}

export function nativeChatToolRunSentence(
  blocks: readonly NativeChatBlock[],
  { live = false }: { live?: boolean },
): string | null {
  return sharedSentence(blocks, { live }, WORDS)
}
