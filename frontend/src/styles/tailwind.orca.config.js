/* CSS-first Tailwind config for the vendored Orca agents settings stylesheet.
 *
 * `important` as a selector makes Tailwind scope every generated utility under that selector
 * (see `important` handling for `@tailwind utilities` in tailwindcss v4), rather than emitting
 * `!important` or a prefix. The two hosts match the `[data-orca-agents]` pane and the
 * `[data-orca-agents-overlay]` token host used by its portaled menus/tooltips, so the Orca pane
 * keeps its donor utilities while none of them can reach Pivot2's HUD, drawers or dialog chrome.
 */
export default {
  important: '[data-orca-agents], [data-orca-agents-overlay]',
}
