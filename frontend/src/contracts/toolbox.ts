import { z } from 'zod'

/** The owner-only staging API is deliberately separate from the existing
 * shared capability library and its PUT/replace contract. */
export interface ToolboxSource {
  kind: 'skill' | 'mcp'
  content: string
  name?: string
  slug?: string
}

export const toolboxSlug = /^[a-z][a-z0-9-]{1,39}$/
export const toolboxDraft = z.strictObject({
  kind: z.enum(['skill', 'mcp']),
  content: z.string().min(1),
  name: z.string().min(1).max(60),
  slug: z.string().regex(toolboxSlug),
  summary: z.string().max(200),
  sha256: z.string().regex(/^[a-f0-9]{64}$/),
})
export type ToolboxDraft = z.infer<typeof toolboxDraft>

export const publishedSkill = z.object({
  kind: z.literal('skill'), slug: z.string().regex(toolboxSlug), name: z.string(),
  enabled: z.literal(false), auto_attach: z.literal(false), access_tier: z.literal('readonly'),
  executable: z.literal(false), sha256: z.string().regex(/^[a-f0-9]{64}$/),
})
