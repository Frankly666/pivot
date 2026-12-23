import type { AppearanceOption } from './appearanceControls'
import { friendlyModelLabel } from './ExecutorAgentIcon'

const VENDOR_LABELS: Readonly<Record<string, string>> = {
  workbuddy: 'WorkBuddy',
  magpie: 'Magpie',
  auto: 'Auto',
  volcengine: 'Volcengine',
  openai: 'OpenAI',
  anthropic: 'Anthropic',
  google: 'Google',
  codex: 'Codex',
  deepseek: 'DeepSeek',
  qwen: 'Qwen',
  moonshot: 'Moonshot',
  zhipu: 'Zhipu',
  hunyuan: 'Hunyuan',
  custom: '其他',
}

export interface ParsedModelOption {
  readonly value: string
  readonly label: string
  readonly vendor: string
  readonly group: string
  readonly hint?: string
  readonly searchText: string
}

export function parseModelOption(rawId: string): ParsedModelOption {
  const value = (rawId || '').trim()
  if (!value) {
    return { value: '', label: '未选择模型', vendor: '', group: '', searchText: '' }
  }
  const friendly = friendlyModelLabel(value)
  const slash = value.indexOf('/')
  const rawVendor = slash > 0 ? value.slice(0, slash) : ''
  const shortId = slash > 0 ? value.slice(slash + 1) : value
  const hasFriendly = Boolean(friendly && friendly !== '自定义模型' && friendly !== value)
  const label = hasFriendly ? friendly : shortId || value
  const hint = hasFriendly && shortId && shortId !== label ? shortId : undefined
  const vendorKey = rawVendor.toLowerCase()
  const group = rawVendor ? (VENDOR_LABELS[vendorKey] ?? rawVendor) : ''
  const searchText = [value, label, shortId, rawVendor, group].filter(Boolean).join(' ').toLowerCase()
  return { value, label, vendor: rawVendor, group, hint, searchText }
}

export function buildModelOptions(ids: readonly string[]): AppearanceOption[] {
  const unique = [...new Set(ids.filter(Boolean))]
  const parsed = unique.map(parseModelOption)
  const buckets = new Map<string, ParsedModelOption[]>()
  for (const entry of parsed) {
    const key = entry.group || '其他'
    const list = buckets.get(key)
    if (list) list.push(entry)
    else buckets.set(key, [entry])
  }
  const multiGroup = buckets.size > 1
  const result: AppearanceOption[] = []
  for (const [group, items] of buckets) {
    for (const item of items) {
      result.push({
        value: item.value,
        label: item.label,
        hint: item.hint,
        group: multiGroup ? group : undefined,
        searchText: item.searchText,
      })
    }
  }
  return result
}

export function filterSelectOptions<T extends { readonly value: string; readonly label: string; readonly hint?: string; readonly group?: string; readonly searchText?: string }>(
  options: readonly T[],
  query: string,
): readonly T[] {
  const needle = query.trim().toLowerCase()
  if (!needle) return options
  const tokens = needle.split(/\s+/).filter(Boolean)
  return options.filter((option) => {
    const haystack = (option.searchText ?? [option.label, option.value, option.hint, option.group].filter(Boolean).join(' ')).toLowerCase()
    return tokens.every((token) => haystack.includes(token))
  })
}
