/* SA-45 · 模式三图标的 donor 字形。
 * Provenance: /workspace/multica/packages/ui/icons/create-icon.ts（createIcon / iconClassName 逐字照抄）
 *   + /workspace/multica/packages/ui/icons/glyphs.ts 的 Sun(:244) / Moon(:186) / Monitor(:185) 三条 IconNode 原文。
 * 只为外观设置页的 SegmentedToggle 模式组引入这三个字形，不改 vendor/multica/stubs/ui/icons.ts
 * （那里其余图标仍是 lucide-react 的 re-export）。donor 图标不自带尺寸：appearance-tab.tsx:218-220 用 className="size-3.5"，
 * 尺寸由 settings-multica.css 的 .mc-segmented__btn--mode svg 落到 14×14。 */
import {
  createElement,
  forwardRef,
  type ForwardRefExoticComponent,
  type RefAttributes,
  type SVGProps,
} from 'react'

export interface IconProps extends Partial<SVGProps<SVGSVGElement>> {
  size?: string | number
}

export type IconComponent = ForwardRefExoticComponent<
  Omit<IconProps, 'ref'> & RefAttributes<SVGSVGElement>
>

/** A glyph's children on the 24×24 grid: `[tag, attributes]` pairs. */
export type IconNode = ReadonlyArray<readonly [string, Record<string, string | number>]>

/** Stroke on the 24px grid; 1.5px at the 18px nav size, 1.33px at 16px. */
export const ICON_STROKE_WIDTH = 2

function iconClassName(name: string, className?: string) {
  const slug = name
    .replace(/Icon$/, '')
    .replace(/([a-z0-9])([A-Z])/g, '$1-$2')
    .replace(/([A-Z])([A-Z][a-z])/g, '$1-$2')
    .toLowerCase()
  return className ? `icon icon-${slug} ${className}` : `icon icon-${slug}`
}

function isLabelled(props: Record<string, unknown>) {
  return Object.keys(props).some((key) => key.startsWith('aria-') || key === 'role' || key === 'title')
}

export function createIcon(name: string, node: IconNode): IconComponent {
  const children = node.map(([tag, attrs], i) => createElement(tag, { key: i, ...attrs }))
  const Icon = forwardRef<SVGSVGElement, Omit<IconProps, 'ref'>>(
    ({ size = 24, strokeWidth = ICON_STROKE_WIDTH, className, children: extra, ...rest }, ref) =>
      createElement(
        'svg',
        {
          ref,
          xmlns: 'http://www.w3.org/2000/svg',
          width: size,
          height: size,
          viewBox: '0 0 24 24',
          fill: 'none',
          stroke: 'currentColor',
          strokeWidth,
          strokeLinecap: 'round',
          strokeLinejoin: 'round',
          'aria-hidden': isLabelled(rest) ? undefined : true,
          className: iconClassName(name, className),
          ...rest,
        },
        ...children,
        extra,
      ),
  )
  Icon.displayName = name
  return Icon
}

/* glyphs.ts:244 */
const SunNode: IconNode = [["circle",{"cx":"12","cy":"12","r":"4","className":"icon-body"}],["path",{"d":"M12 2.75v1.5M12 19.75v1.5M2.75 12h1.5M19.75 12h1.5M5.46 5.46l1.06 1.06M17.48 17.48l1.06 1.06M5.46 18.54l1.06-1.06M17.48 6.52l1.06-1.06"}]]
/* glyphs.ts:186 */
const MoonNode: IconNode = [["path",{"d":"M20.25 14.25A8.5 8.5 0 1 1 9.75 3.75a6.5 6.5 0 0 0 10.5 10.5Z","className":"icon-body"}]]
/* glyphs.ts:185 —— System 显示器里有终端提示符（icon-cut 那条）。 */
const MonitorNode: IconNode = [["path",{"d":"M2.5 8.5 C2.5 6 2.5 4.96 3.23 4.23 C3.96 3.5 5 3.5 7.5 3.5 L16.5 3.5 C19 3.5 20.04 3.5 20.77 4.23 C21.5 4.96 21.5 6 21.5 8.5 L21.5 12 C21.5 14.5 21.5 15.54 20.77 16.27 C20.04 17 19 17 16.5 17 L7.5 17 C5 17 3.96 17 3.23 16.27 C2.5 15.54 2.5 14.5 2.5 12 Z","className":"icon-body"}],["path",{"d":"M8.5 20.75h7"}],["path",{"d":"M7.25 8.5L9.75 10.5 7.25 12.5M12.5 12.75h4","className":"icon-cut"}]]

/* donor packages/ui/icons/index.ts 的导出方式：createIcon(name, glyph.X)。 */
export const Sun = createIcon("Sun", SunNode)
export const Moon = createIcon("Moon", MoonNode)
export const Monitor = createIcon("Monitor", MonitorNode)
