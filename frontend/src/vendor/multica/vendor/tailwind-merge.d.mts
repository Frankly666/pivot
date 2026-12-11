/* Verbatim subset of tailwind-merge 2.6.1's dist/types.d.ts for the port's
 * `extendTailwindMerge` call (see components/cn.ts). */
export type ClassNameValue = string | null | undefined | boolean | ClassNameValue[]
export type DefaultThemeGroupIds = 'color' | 'font' | 'text' | 'font-weight' | 'tracking' | 'leading' | 'breakpoint' | 'container' | 'spacing' | 'radius' | 'shadow' | 'inset-shadow' | 'drop-shadow' | 'blur' | 'perspective' | 'aspect' | 'ease' | 'animate'
export type DefaultClassGroupIds = string
export interface ConfigExtension<ClassGroupIds extends string, ThemeGroupIds extends string> {
  override?: Partial<Record<string, unknown>>
  extend?: {
    theme?: Partial<Record<ThemeGroupIds, readonly unknown[] | Record<string, readonly unknown[]>>>
    classGroups?: Record<string, unknown>
    conflictingClassGroups?: Record<string, readonly string[]>
    conflictingClassGroupModifiers?: Record<string, readonly string[]>
    orderSensitiveModifiers?: readonly string[]
  }
}
export declare function extendTailwindMerge<AdditionalClassGroupIds extends string = never, AdditionalThemeGroupIds extends string = never>(
  configExtension: ConfigExtension<DefaultClassGroupIds | AdditionalClassGroupIds, DefaultThemeGroupIds | AdditionalThemeGroupIds>,
): (...classLists: ClassNameValue[]) => string
