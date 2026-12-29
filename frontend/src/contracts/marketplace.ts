import type { CapabilityView, Tier } from './capabilities'

export type MarketplaceKind = 'skill' | 'mcp' | 'plugin'
export type MarketplaceUpdatePolicy = 'auto' | 'manual'

export interface MarketplaceCategory {
  readonly id: string
  readonly label: string
}

export interface MarketplaceSource {
  readonly id: string
  readonly name: string
  readonly kind: 'builtin' | 'http' | 'local_dir'
  readonly location: string
  readonly enabled: boolean
  readonly count: number
  readonly error: string | null
  readonly created_at?: string
}

export interface MarketplaceItem {
  readonly id: string
  readonly catalog_id: string
  readonly catalog_name: string
  readonly kind: MarketplaceKind
  readonly slug: string
  readonly name: string
  readonly version: string
  readonly publisher: string
  readonly verified: boolean
  readonly category: string
  readonly featured: boolean
  readonly summary: string
  readonly access_tier: Tier
  readonly permissions: readonly string[]
  readonly env_keys: readonly string[]
  readonly env_status: Readonly<Record<string, boolean>>
  readonly source_url: string
  readonly cover_url: string | null
  readonly install_count: number | null
  readonly added_at: string
  readonly sha256: string
  readonly preview: string
  readonly executable: boolean
  readonly review_required: boolean
  readonly installed: boolean
  readonly enabled: boolean
  readonly auto_attach: boolean
  readonly installed_version: string | null
  readonly installed_sha256: string | null
  readonly update_available: boolean
  readonly update_hold_reason: 'access' | 'repository' | null
  readonly builtin_plugin?: boolean
}

export interface MarketplaceCustomInstalled {
  readonly kind: MarketplaceKind
  readonly slug: string
  readonly name: string
  readonly summary: string
  readonly access_tier: Tier
  readonly enabled: boolean
  readonly auto_attach: boolean
  readonly source: string
  readonly sha256: string
}

export interface MarketplaceSnapshot {
  readonly schema_version: number
  readonly update_policy: MarketplaceUpdatePolicy
  readonly categories: readonly MarketplaceCategory[]
  readonly sources: readonly MarketplaceSource[]
  readonly items: readonly MarketplaceItem[]
  readonly installed_count: number
  readonly custom_installed: readonly MarketplaceCustomInstalled[]
}

export interface MarketplaceInstallReq {
  readonly item_id?: string
  readonly url?: string
  readonly definition?: Record<string, unknown>
  readonly auto_enable?: boolean
}

export interface MarketplaceInstallResult {
  readonly capability: CapabilityView
  readonly item_id?: string | null
}

export interface McpLiveTool {
  readonly name: string
  readonly description: string
  readonly inputSchema: Record<string, unknown>
}

export interface McpLiveServer {
  readonly slug: string
  readonly name: string
  readonly type: string
  readonly enabled: boolean
  readonly env_keys: readonly string[]
  readonly missing_env_keys: readonly string[]
  readonly status: 'ready' | 'missing_env' | 'error'
  readonly error: string | null
  readonly tools: readonly McpLiveTool[]
}
