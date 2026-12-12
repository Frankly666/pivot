export type Kind = 'skill' | 'mcp' | 'tool'
export type Tier = 'readonly' | 'worktree' | 'external'
export interface Capability {
  kind: Kind
  slug: string
  name: string
  summary: string
  category: string
  access_tier: Tier
  executors: string[]
  requires: string[]
  enabled: boolean
  auto_attach: boolean
  content?: string | null
}
export interface CapabilityView extends Capability {
  worker_env?: Record<string, boolean>
  missing_env_keys?: string[]
  env_keys: string[]
  executable: boolean
  installed?: boolean
  sha256: string
  source: string
}
export type Server = { type: 'http'; url: string; headers: Record<string, string> }
  | { type: 'stdio'; command: string; args: string[]; env: Record<string, string> }
export interface CapabilityDefinition extends Capability {
  mcp?: Record<string, Server>
  command?: string
  args?: string[]
  usage?: string
}
export type CapabilityWrite = { method: 'PUT'; body: CapabilityDefinition }
  | { method: 'PATCH'; body: Partial<Pick<Capability, 'enabled' | 'auto_attach'>> }
  | { method: 'DELETE'; body?: never }
