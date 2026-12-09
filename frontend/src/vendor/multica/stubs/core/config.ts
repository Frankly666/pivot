export function useConfigStore<T>(sel: (s: { locale: string }) => T): T {
  return sel({ locale: 'zh-CN' })
}
