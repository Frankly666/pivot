/** Thin Mantine 9 theme mapping onto Pivot Official Light CSS variables. No Tailwind, no hard-coded brand blue. */
import { createTheme } from '@mantine/core'

/**
 * Mantine's `colors` array must be concrete values, so the accent ramp is derived
 * from `--accent` with CSS color-mix at ten stops; radii / fonts / component
 * defaults reference the same tokens the rest of the console uses.
 */
const accentRamp = [
  'color-mix(in srgb, var(--accent) 92%, white)',
  'color-mix(in srgb, var(--accent) 82%, white)',
  'color-mix(in srgb, var(--accent) 70%, white)',
  'color-mix(in srgb, var(--accent) 55%, white)',
  'color-mix(in srgb, var(--accent) 35%, white)',
  'color-mix(in srgb, var(--accent) 18%, white)',
  'var(--accent)',
  'color-mix(in srgb, var(--accent) 85%, var(--ink))',
  'color-mix(in srgb, var(--accent) 65%, var(--ink))',
  'color-mix(in srgb, var(--accent) 45%, var(--ink))',
] as const

export const pivotTheme = createTheme({
  primaryColor: 'pivot',
  primaryShade: 6,
  colors: {
    pivot: [...accentRamp],
    running: [
      'var(--status-running)', 'var(--status-running)', 'var(--status-running)', 'var(--status-running)',
      'var(--status-running)', 'var(--status-running)', 'var(--status-running)', 'var(--status-running)',
      'var(--status-running)', 'var(--status-running)',
    ],
    blocked: [
      'var(--status-blocked)', 'var(--status-blocked)', 'var(--status-blocked)', 'var(--status-blocked)',
      'var(--status-blocked)', 'var(--status-blocked)', 'var(--status-blocked)', 'var(--status-blocked)',
      'var(--status-blocked)', 'var(--status-blocked)',
    ],
  },
  fontFamily: 'var(--font-sans, system-ui, sans-serif)',
  fontFamilyMonospace: 'var(--font-mono, ui-monospace, monospace)',
  defaultRadius: 'md',
  radius: {
    xs: 'var(--radius-sm)',
    sm: 'var(--radius-sm)',
    md: 'var(--radius-md)',
    lg: 'var(--radius-lg)',
    xl: 'var(--radius-card)',
  },
  white: 'var(--surface)',
  black: 'var(--ink)',
  components: {
    Button: { defaultProps: { color: 'pivot' } },
    Switch: { defaultProps: { color: 'pivot' } },
    Alert: { defaultProps: { radius: 'md' } },
    Drawer: { defaultProps: { position: 'right', size: 'md', withinPortal: false } },
  },
})
