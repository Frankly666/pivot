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

export type ModelPickerRole = 'super-agent' | 'worker'

export interface ModelOperatorMeta {
  readonly id: string
  readonly label: string
  readonly iconKey?: 'claude-code' | 'codex' | 'gemini'
}

export interface OperatorModelItem {
  readonly value: string
  readonly label: string
  readonly shortId: string
  readonly operatorId: string
  readonly operatorLabel: string
  readonly iconKey?: 'claude-code' | 'codex' | 'gemini'
  readonly flash: boolean
  readonly smart: boolean
  readonly debug: boolean
  readonly searchText: string
}

export interface OperatorModelGroup {
  readonly id: string
  readonly label: string
  readonly iconKey?: 'claude-code' | 'codex' | 'gemini'
  readonly flashCount: number
  readonly items: readonly OperatorModelItem[]
}

const GATEWAY_PREFIXES = new Set(['magpie', 'workbuddy'])

const OPERATOR_RULES: readonly { readonly id: string; readonly label: string; readonly iconKey?: 'claude-code' | 'codex' | 'gemini'; readonly re: RegExp }[] = [
  { id: 'anthropic', label: 'Anthropic', iconKey: 'claude-code', re: /^(claude|anthropic)/i },
  { id: 'openai', label: 'OpenAI', iconKey: 'codex', re: /^(gpt|codex|o[134]($|[-_.]|\b)|openai)/i },
  { id: 'google', label: 'Google', iconKey: 'gemini', re: /^(gemini|google)/i },
  { id: 'hunyuan', label: '腾讯混元', re: /^(hy\d|hunyuan)/i },
  { id: 'deepseek', label: 'DeepSeek', re: /^deepseek/i },
  { id: 'zhipu', label: '智谱 GLM', re: /^(glm|zhipu)/i },
  { id: 'moonshot', label: 'Moonshot Kimi', re: /^(kimi|moonshot)/i },
  { id: 'minimax', label: 'MiniMax', re: /^minimax/i },
  { id: 'qwen', label: '通义千问', re: /^qwen/i },
  { id: 'volcengine', label: '火山引擎', re: /^(doubao|ark|volcengine)/i },
]

function stripGatewayPrefix(rawId: string): { readonly modelPart: string; readonly explicitVendor: string } {
  let rest = (rawId || '').trim()
  let explicitVendor = ''
  while (rest.includes('/')) {
    const slash = rest.indexOf('/')
    const head = rest.slice(0, slash)
    if (!GATEWAY_PREFIXES.has(head.toLowerCase())) {
      explicitVendor = head
      rest = rest.slice(slash + 1)
      break
    }
    rest = rest.slice(slash + 1)
  }
  return { modelPart: rest || rawId.trim(), explicitVendor }
}

/** Classifies a model ID into its true model operator (stripping Magpie/WorkBuddy gateway prefixes). */
export function detectModelOperator(rawId: string): ModelOperatorMeta {
  const { modelPart, explicitVendor } = stripGatewayPrefix(rawId)
  for (const rule of OPERATOR_RULES) {
    if (rule.re.test(modelPart) || (explicitVendor && rule.re.test(explicitVendor))) {
      return { id: rule.id, label: rule.label, iconKey: rule.iconKey }
    }
  }
  if (explicitVendor) {
    const key = explicitVendor.toLowerCase()
    const label = VENDOR_LABELS[key] ?? (explicitVendor.charAt(0).toUpperCase() + explicitVendor.slice(1))
    return { id: key, label }
  }
  return { id: 'other', label: '其他' }
}

export function modelBrandKey(rawId: string): 'claude-code' | 'codex' | 'gemini' | null {
  return detectModelOperator(rawId).iconKey ?? null
}

export function isDebugModel(rawId: string): boolean {
  const { modelPart } = stripGatewayPrefix(rawId)
  return /^echo($|[-_])/i.test(modelPart)
}

export function isFlashModel(rawId: string): boolean {
  if (isDebugModel(rawId)) return false
  const { modelPart } = stripGatewayPrefix(rawId)
  return /flash|fast|haiku|mini|lite|highspeed|turbo|nano|air/i.test(modelPart)
}

export function smartModelScore(rawId: string): number {
  if (isDebugModel(rawId)) return -1000
  const { modelPart } = stripGatewayPrefix(rawId)
  const lower = modelPart.toLowerCase()
  let score = 0
  if (/\bopus\b|-opus/.test(lower)) score += 90
  if (/\bsonnet\b|-sonnet/.test(lower)) score += 75
  if (/codex/.test(lower)) score += 72
  if (/gpt-[6-9]/.test(lower)) score += 88
  if (/gpt-5/.test(lower)) score += 74
  if (/^o[34]($|[-_])/.test(lower)) score += 80
  if (/pro/.test(lower)) score += 62
  if (/max/.test(lower)) score += 58
  if (/std/.test(lower)) score += 48
  if (/r1|reasoner|thinking/.test(lower)) score += 66
  if (/5\.5|5\.4|4\.1|k3\.1|m4/.test(lower)) score += 20
  else if (/5\.3|5\.2|4|k3/.test(lower)) score += 12
  if (isFlashModel(rawId)) score -= 45
  return score
}

function flashScore(rawId: string): number {
  if (isDebugModel(rawId)) return -1000
  if (!isFlashModel(rawId)) return -100
  const lower = stripGatewayPrefix(rawId).modelPart.toLowerCase()
  let score = 50
  if (/hy4\.1-flash|hy4flash/.test(lower)) score += 40
  else if (/deepseek.*flash/.test(lower)) score += 32
  else if (/glm.*flash(?!x)/.test(lower)) score += 28
  else if (/haiku/.test(lower)) score += 26
  else if (/gemini.*flash/.test(lower)) score += 25
  else if (/flash/.test(lower)) score += 20
  if (/highspeed/.test(lower)) score -= 4
  if (/aicc/.test(lower)) score -= 6
  return score
}

const WORKER_OPERATOR_ORDER = ['anthropic', 'openai', 'google', 'hunyuan', 'deepseek', 'zhipu', 'moonshot', 'minimax', 'qwen', 'volcengine', 'other']

/** Groups models by true operator, putting Flash models first for Super Agent and smart models first for Workers. */
export function groupModelsByProvider(
  ids: readonly string[],
  role: ModelPickerRole = 'super-agent',
): { readonly recommended: readonly OperatorModelItem[]; readonly groups: readonly OperatorModelGroup[] } {
  const unique = [...new Set(ids.map((id) => id.trim()).filter(Boolean))]
  const items: OperatorModelItem[] = unique.map((value) => {
    const op = detectModelOperator(value)
    const { modelPart } = stripGatewayPrefix(value)
    const flash = isFlashModel(value)
    const debug = isDebugModel(value)
    const smart = !flash && !debug && smartModelScore(value) >= 45
    return {
      value,
      label: modelPart || value,
      shortId: modelPart || value,
      operatorId: op.id,
      operatorLabel: op.label,
      iconKey: op.iconKey,
      flash,
      smart,
      debug,
      searchText: `${value} ${modelPart} ${op.id} ${op.label}`.toLowerCase(),
    }
  })

  const sortItems = (list: OperatorModelItem[]) =>
    list.sort((a, b) => {
      if (a.debug !== b.debug) return Number(a.debug) - Number(b.debug)
      if (role === 'super-agent') {
        if (a.flash !== b.flash) return Number(b.flash) - Number(a.flash)
        const diff = flashScore(b.value) - flashScore(a.value)
        if (diff !== 0) return diff
        return smartModelScore(b.value) - smartModelScore(a.value) || a.label.localeCompare(b.label)
      }
      const diff = smartModelScore(b.value) - smartModelScore(a.value)
      if (diff !== 0) return diff
      if (a.flash !== b.flash) return Number(a.flash) - Number(b.flash)
      return a.label.localeCompare(b.label)
    })

  const bucketMap = new Map<string, { id: string; label: string; iconKey?: 'claude-code' | 'codex' | 'gemini'; items: OperatorModelItem[] }>()
  for (const item of items) {
    let bucket = bucketMap.get(item.operatorId)
    if (!bucket) {
      bucket = { id: item.operatorId, label: item.operatorLabel, iconKey: item.iconKey, items: [] }
      bucketMap.set(item.operatorId, bucket)
    }
    bucket.items.push(item)
  }

  const groups: OperatorModelGroup[] = [...bucketMap.values()].map((bucket) => ({
    id: bucket.id,
    label: bucket.label,
    iconKey: bucket.iconKey,
    flashCount: bucket.items.filter((i) => i.flash).length,
    items: sortItems(bucket.items),
  }))

  groups.sort((a, b) => {
    if (role === 'super-agent') {
      const aHas = a.flashCount > 0
      const bHas = b.flashCount > 0
      if (aHas !== bHas) return Number(bHas) - Number(aHas)
      if (b.flashCount !== a.flashCount) return b.flashCount - a.flashCount
    }
    const ai = WORKER_OPERATOR_ORDER.indexOf(a.id)
    const bi = WORKER_OPERATOR_ORDER.indexOf(b.id)
    return (ai === -1 ? 99 : ai) - (bi === -1 ? 99 : bi) || a.label.localeCompare(b.label)
  })

  const recommended = (role === 'super-agent'
    ? items.filter((item) => item.flash).sort((a, b) => flashScore(b.value) - flashScore(a.value))
    : items.filter((item) => !item.flash && !item.debug).sort((a, b) => smartModelScore(b.value) - smartModelScore(a.value))
  ).slice(0, 4)

  return { recommended, groups }
}
