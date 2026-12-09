/* Verbatim-shape stand-in for Multica's `cn` (packages/ui/lib/utils.ts):
 * clsx + tailwind-merge. Pivot has neither dependency; this adapter keeps the
 * same call signature and folds only whitespace so vendored TSX needs no edits
 * beyond import paths. No CSS or values are authored here. */
export type ClassValue = string | false | null | undefined

export function cn(...values: ClassValue[]): string {
  return values.filter(Boolean).join(' ')
}
