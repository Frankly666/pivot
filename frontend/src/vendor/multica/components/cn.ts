/* Verbatim port of /workspace/multica/packages/ui/lib/utils.ts (clsx +
 * extendTailwindMerge). The old "verbatim-shape stand-in" only joined the
 * class strings, so donor `cn()` calls kept conflicting utilities (e.g. the
 * Card's `bg-surface` alongside `bg-[color-mix(...)]`, or `py-4` alongside
 * `!py-0`) and needed an unlayered CSS patch to make the highlight visible.
 *
 * The two upstream runtime packages are vendored verbatim into
 * vendor/multica/vendor/ (dist bundles, same versions as the donor's
 * node_modules: clsx 2.1.1, tailwind-merge 2.6.1) so the port has the real
 * conflict-group resolution without a new npm dependency. */
import { clsx, type ClassValue } from '../vendor/clsx.mjs'
import { extendTailwindMerge } from '../vendor/tailwind-merge.mjs'

const twMerge = extendTailwindMerge({
  extend: {
    // Component radii from packages/ui/styles/theme-variables.css.
    theme: {
      radius: [
        'page',
        'card',
        'menu',
        'menu-item',
        'popover',
        'dialog',
        'tooltip',
        'input',
        'button',
        'button-sm',
        'avatar',
        'nav-item',
        'rail-item',
        'label',
        'issue-group-header',
        'board-column',
        'board-card',
      ],
    },
    classGroups: {
      'font-size': [
        {
          text: [
            'micro',
            'caption',
            'label',
            'body',
            'body-lg',
            'title-sm',
            'title',
            'title-lg',
            'display-sm',
            'display',
            'site-display',
            'site-heading',
            'site-title',
            'site-card',
            'site-body',
            'site-small',
            'site-label',
          ],
        },
      ],
    },
  },
})

export type { ClassValue }

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}
