// @ts-nocheck
// SA-58: donor JSX (CommentInput / CommentCard / ProcessActivityBlock /
// PullRequestList) reads labelled text through useT(namespace). Load the
// verbatim Multica locale JSON so visible strings come from the donor, and
// interpolate {{count}} / {{name}} the way the donor's i18n helper does.
import issuesZh from './issues.zh-Hans.json'
import editorZh from './editor.zh-Hans.json'

const DICTS: Record<string, any> = { issues: issuesZh, editor: editorZh }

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
export function useLocale() { return 'zh-CN' }
export function useTimeAgo() {
  return (dateStr: string) => { try { return new Date(dateStr).toLocaleString('zh-CN', { hour12: false }) } catch { return dateStr } }
}
export type ActivityT = ReturnType<typeof makeT>
export type IssuesT = ActivityT
