/** A composer gesture, never a handler for messages or tool output.
 * null is ordinary conversation; an empty string opens the picker. */
export function skillCommand(text: string): string | null {
  const command = /^\/(?:skill|沉淀技能)(?:\s+([\s\S]*))?$/.exec(text.trim())
  return command ? command[1]?.trim() ?? '' : null
}
