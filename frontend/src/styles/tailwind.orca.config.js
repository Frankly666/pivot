/* CSS-first Tailwind config for the vendored Orca native-chat stylesheet.
 * `important` as a selector scopes every generated utility under the Orca chat host
 * (and its portaled sheet/dialog wrappers), instead of emitting them globally where
 * they would collide with Pivot2's Multica/HUD class names. */
export default {
  important: '[data-orca-chat], [data-orca-chat-portal]',
}
