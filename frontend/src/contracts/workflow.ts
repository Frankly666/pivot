import { z } from 'zod'

// Keep only the fields the registered catalog displays. Runtime manifests
// can legitimately include capabilities unavailable to the private importer.
export const registeredCatalog = z.array(z.object({
  name: z.string(), version: z.string(), summary: z.string(), when_to_use: z.string(),
  requires: z.array(z.string()), access: z.string(), executor: z.string(),
  outputs: z.array(z.string()), renderer: z.string(),
  source: z.string().optional(), slug: z.string().optional(),
}))

/** Fail closed if a future importer returns permissions or fields that this
 * review UI cannot describe. The shared runtime catalog has a broader schema. */
export const importedWorkflow = z.strictObject({
  apiVersion: z.literal('pivot.plugin/v1'),
  name: z.string().regex(/^[a-z][a-z0-9-]{1,39}$/),
  version: z.string().regex(/^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$/),
  summary: z.string().min(1).max(40),
  when_to_use: z.string().min(1).max(60),
  inputs: z.union([
    z.strictObject({}),
    z.strictObject({ goal: z.strictObject({ type: z.literal('string'), required: z.literal(true) }) }),
  ]),
  outputs: z.tuple([z.literal('report')]),
  requires: z.union([z.tuple([]), z.tuple([z.literal('os=linux')])]),
  access: z.literal('readonly'),
  runner: z.strictObject({
    executor: z.literal('claude-code'),
    model: z.enum(['workbuddy/hy4std', 'workbuddy/hy4flash']),
    timeout_s: z.number().int().min(10).max(7200),
  }),
  skills: z.tuple([]),
  followups: z.tuple([]),
  ui: z.strictObject({ renderer: z.enum(['report', 'generic']) }),
  coordination: z.strictObject({ prompt: z.string().max(480), recommend: z.tuple([]) }),
  executor: z.literal('claude-code'),
  renderer: z.enum(['report', 'generic']),
  sha256: z.string().regex(/^[0-9a-f]{64}$/),
}).refine(view => view.ui.renderer === view.renderer)

export type ImportedWorkflow = z.infer<typeof importedWorkflow>
