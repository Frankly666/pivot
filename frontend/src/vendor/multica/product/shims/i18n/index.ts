// @ts-nocheck
export function useT(_ns?: string) {
  const t = (fn: any, _vars?: any) => {
    try { return String(fn(new Proxy({}, { get: () => new Proxy({}, { get: (_t, p) => String(p) }) }))) } catch { return '…' }
  }
  return { t, locale: 'zh-CN' }
}
export function useLocale() { return 'zh-CN' }
export function useTimeAgo() {
  return (dateStr: string) => { try { return new Date(dateStr).toLocaleString('zh-CN', { hour12: false }) } catch { return dateStr } }
}
export type ActivityT = any
export type IssuesT = any
