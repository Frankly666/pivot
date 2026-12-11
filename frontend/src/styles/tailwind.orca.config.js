/* CSS-first Tailwind config for the vendored Orca agents settings stylesheet.
 *
 * `important` as a selector makes Tailwind scope every generated utility under that selector
 * (see `important` handling for `@tailwind utilities` in tailwindcss v4), rather than emitting
 * `!important` or a prefix. The two hosts match the `[data-orca-agents]` pane and the
 * `[data-orca-portal]` wrapper that `usePortalContainer()` puts on Orca's Radix portal content
 * (select / dropdown / context menu / tooltip / popover / hover-card / dialog / command), which
 * renders into document.body and so is not a descendant of the pane. The Orca pane and ONLY its
 * own portaled overlays keep their donor utilities; none can reach Pivot2's HUD, drawers, dialog
 * chrome, or Multica's portaled overlays, which never carry `data-orca-portal`.
 */
export default {
  important: '[data-orca-agents], [data-orca-portal]',
}
