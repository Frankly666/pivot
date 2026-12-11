// @ts-nocheck
// SA-58: donor JSX (CommentInput / CommentCard / ProcessActivityBlock /
// PullRequestList) reads labelled text through useT(namespace). Load the
// verbatim Multica locale JSON so visible strings come from the donor, and
// interpolate {{count}} / {{name}} the way the donor's i18n helper does.
import issuesZh from './issues.zh-Hans.json'
import editorZh from './editor.zh-Hans.json'
// Step3 dialog rework: the donor useTimeAgo reads `common` (time.just_now /
// minutes_ago / hours_ago / days_ago). Verbatim copy of
// packages/views/locales/zh-Hans/common.json.
import commonZh from './common.zh-Hans.json'
// packages/ui/components/common/file-upload-button.tsx:25-27 reads
// useTranslation("ui") → attach_file; verbatim copy of
// packages/views/locales/zh-Hans/ui.json.
import uiZh from './ui.zh-Hans.json'

const DICTS: Record<string, any> = { issues: issuesZh, editor: editorZh, common: commonZh, ui: uiZh }

function interpolate(template: string, vars?: Record<string, unknown>): string {
  return template.replace(/\{\{(\w+)\}\}/g, (_m, key) => String(vars?.[key] ?? ''))
}

/** `t(($) => $.comment.more_actions, { count })` — the donor's accessor form.
 *  `$.comment` needs to stay traversable while `$.comment.more_actions`
 *  stringifies to the locale value (a primitive String wrapper does both). */
function makeT(dict: any) {
  const t = (fn: any, vars?: Record<string, unknown>) => {
    const resolve = (path: string[]): string => {
      let node: any = dict
      for (const part of path) node = node?.[part]
      if (typeof node === 'string') return interpolate(node, vars)
      // Pluralization: donor locales carry `_one` / `_other` suffixes.
      const count = Number(vars?.count)
      if (Number.isFinite(count) && path.length > 0) {
        const leaf = path[path.length - 1]
        let plural: any = dict
        for (const part of [...path.slice(0, -1), `${leaf}_${count === 1 ? 'one' : 'other'}`]) plural = plural?.[part]
        if (typeof plural === 'string') return interpolate(plural, vars)
      }
      return path.join('.')
    }
    /** String object: coercion to a string yields the locale value, while
     *  `get` returns another accessor for deeper keys. */
    const accessor = (path: string[]): any => new Proxy(Object(resolve(path)), {
      get(_target, key: string | symbol) {
        if (key === Symbol.toPrimitive || key === 'toString' || key === 'valueOf') return () => resolve(path)
        if (key === 'then') return undefined
        if (typeof key === 'string') return accessor([...path, key])
        return Reflect.get(_target, key)
      },
    })
    try {
      const value = fn(accessor([]))
      return typeof value === 'string' ? value : String(value ?? '')
    } catch {
      return '…'
    }
  }
  return t
}

export function useT(ns = 'issues') {
  return { t: makeT(DICTS[ns] ?? issuesZh) }
}
/** packages/ui/components/common/file-upload-button.tsx:25-27's
 *  `useTranslation("ui")` resolves through the same donor locale dicts. */
export function useTranslation(ns = 'ui') {
  return { t: makeT(DICTS[ns] ?? uiZh) }
}
export function useLocale() { return 'zh-CN' }
/* Step3 dialog rework · relative time, ported from
 * packages/views/i18n/use-time-ago.ts (verbatim segmentation; the `common`
 * locale strings are the donor's own). The old shim returned
 * `toLocaleString('zh-CN')`, which is absolute time: in the process block's
 * folded header it pushed the summary label out ("状态改为 进…" next to
 * "2026/12/9 18:00:00 – 2026/12/9 18:07:00").
 * Tooltips are NOT touched: comment-card.tsx / process-activity-block.tsx
 * still render `new Date(...).toLocaleString(locale)` in TooltipContent,
 * exactly as the donor does. */
export function useTimeAgo() {
  const { t } = useT('common')
  return (dateStr: string): string => {
    const diff = Date.now() - new Date(dateStr).getTime()
    const minutes = Math.floor(diff / 60000)
    if (minutes < 1) return t(($: any) => $.time.just_now)
    if (minutes < 60) return t(($: any) => $.time.minutes_ago, { count: minutes })
    const hours = Math.floor(minutes / 60)
    if (hours < 24) return t(($: any) => $.time.hours_ago, { count: hours })
    const days = Math.floor(hours / 24)
    return t(($: any) => $.time.days_ago, { count: days })
  }
}
export type ActivityT = ReturnType<typeof makeT>
export type IssuesT = ActivityT
