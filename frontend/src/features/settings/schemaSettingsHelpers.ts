import type { AppearanceOption } from './appearanceControls'

export type ModeChoice = 'light' | 'dark' | 'system'
export type LeadingChoice = 'compact' | 'default' | 'relaxed'
export type UiFont = 'inter' | 'system' | 'serif' | 'mono'
export type CjkFont = 'sans' | 'serif' | 'kai'
export type CodeFont = 'geist' | 'jetbrains' | 'system'
export const FOLLOW_UI = 'ui'
export const UI_FONTS: readonly UiFont[] = ['inter', 'system', 'serif', 'mono']
export const CJK_FONTS: readonly CjkFont[] = ['sans', 'serif', 'kai']
export const CODE_FONTS: readonly CodeFont[] = ['geist', 'jetbrains', 'system']
export const FONT_SIZES = [12, 13, 14, 15, 16] as const
export const DEFAULT_FONT_SIZE = 14
export const CONTENT_SIZES = [12, 13, 14, 15, 16, 17, 18] as const
export const UI_FONT_NAME: Record<UiFont, string> = { inter: 'Inter', system: 'SF Pro / Segoe UI', serif: 'Source Serif 4', mono: 'Geist Mono' }
export const UI_FONT_HINT: Record<UiFont, string> = { inter: '默认', system: '系统', serif: '衬线', mono: '等宽' }
export const CODE_FONT_NAME: Record<CodeFont, string> = { geist: 'Geist Mono', jetbrains: 'JetBrains Mono', system: 'SF Mono / Consolas' }
export const CODE_FONT_HINT: Record<CodeFont, string> = { geist: '默认', jetbrains: '连字', system: '系统等宽' }
export const CJK_FONT_NAME: Record<CjkFont, string> = { sans: '黑体', serif: '宋体', kai: '楷体' }
export const CJK_SAMPLE = '永和九年，岁在癸丑'
export const UI_FONT_FAMILY: Record<UiFont, string | undefined> = { inter: undefined, system: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial', serif: 'var(--mc-font-serif)', mono: 'var(--mc-font-mono)' }
export const CJK_FONT_FAMILY: Record<CjkFont, string | undefined> = { sans: undefined, serif: 'var(--mc-font-cjk-serif)', kai: 'var(--mc-font-cjk-kai)' }
export const CODE_FONT_FAMILY: Record<CodeFont, string | undefined> = { geist: 'var(--mc-font-mono)', jetbrains: 'var(--mc-font-mono)', system: 'ui-monospace, "SF Mono", Menlo, Consolas, monospace' }

export function fontOptions(follow: boolean): AppearanceOption[] {
  return [
    ...(follow ? [{ value: FOLLOW_UI, label: '跟随界面' }] : []),
    ...UI_FONTS.map(id => ({ value: id, label: UI_FONT_NAME[id], family: UI_FONT_FAMILY[id], hint: UI_FONT_HINT[id] })),
  ]
}
export function cjkOptions(follow: boolean): AppearanceOption[] {
  return [
    ...(follow ? [{ value: FOLLOW_UI, label: '跟随界面' }] : []),
    ...CJK_FONTS.map(id => ({ value: id, label: CJK_FONT_NAME[id], family: CJK_FONT_FAMILY[id], hint: CJK_SAMPLE, group: '内置' })),
  ]
}
export function codeOptions(): AppearanceOption[] {
  return CODE_FONTS.map(id => ({ value: id, label: CODE_FONT_NAME[id], family: CODE_FONT_FAMILY[id], hint: CODE_FONT_HINT[id] }))
}
