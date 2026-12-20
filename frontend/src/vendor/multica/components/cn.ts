// Keep the Multica conflict groups on upstream v2. Orca uses v3.
import { clsx, type ClassValue } from 'clsx'
import { extendTailwindMerge } from 'multica-tailwind-merge'

const twMerge = extendTailwindMerge<never, 'radius'>({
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
