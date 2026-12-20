// Rebuild Orca Tailwind utilities from active source files and donor directives.
// The live Pivot overrides in orca-native-chat.css load separately in the app.
import { compile } from '@tailwindcss/node'
import { execFileSync } from 'node:child_process'
import { existsSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { extname, relative, resolve } from 'node:path'
import postcss from 'postcss'

const srcRoot = resolve(import.meta.dirname, '../src')
const base = resolve(srcRoot, 'styles')
const donorCommit = '5bf233e1594a11c013c0f220866f3c0ff7b0686e'
const withCritical = process.argv.includes('--with-critical')

const EXCLUDED_CSS = new Set([
  'styles/orca-native-chat.css',
  'styles/orca-native-chat.chat.css',
  'styles/orca-native-chat.critical.css',
  'styles/tailwind.orca.entry.css',
])
const EXTRA_SCAN_PATHS = [
  'vendor/orca/src/renderer/src/components/ui/collapsible.tsx',
  'vendor/orca/src/renderer/src/lib/class-names.ts',
  'vendor/orca/src/shared/native-chat',
  'vendor/orca/src/shared/orchestration',
  'vendor/orca/src/shared/dock',
]
const SCAN_EXTS = new Set(['.ts', '.tsx', '.css'])
const TOKEN_RE = /[A-Za-z0-9_:/\[\].%(),@'"+=*&>~-]*[A-Za-z0-9_\-\]][A-Za-z0-9_:/\[\].%(),@'"+=*&>~-]*/g

function walk(target, out, skipVendor = true) {
  if (!existsSync(target)) return
  const st = statSync(target)
  if (st.isFile()) {
    if (SCAN_EXTS.has(extname(target))) out.push(target)
    return
  }
  for (const name of readdirSync(target).sort()) {
    const child = resolve(target, name)
    const rel = relative(srcRoot, child).replaceAll('\\', '/')
    if (skipVendor && (rel === 'vendor' || rel.startsWith('vendor/'))) continue
    if (EXCLUDED_CSS.has(rel)) continue
    walk(child, out, skipVendor)
  }
}

function extractDonorDirectives() {
  const donor = execFileSync('git', ['show', `${donorCommit}:frontend/src/styles/orca-native-chat.css`], {
    cwd: base, encoding: 'utf8', maxBuffer: 2 ** 22,
  })
  const root = postcss.parse(donor)
  const blocks = []
  for (const node of root.nodes) {
    if (node.type === 'atrule' && (node.name === 'custom-variant' || node.name === 'theme' || node.name === 'utility')) {
      const text = node.toString().trim()
      blocks.push(node.nodes ? text : (text.endsWith(';') ? text : `${text};`))
    }
  }
  return blocks.join('\n\n')
}

function collectCandidates() {
  const files = []
  walk(srcRoot, files, true)
  for (const rel of EXTRA_SCAN_PATHS) walk(resolve(srcRoot, rel), files, false)
  const found = new Set()
  for (const file of files) {
    const text = readFileSync(file, 'utf8')
    for (const match of text.matchAll(TOKEN_RE)) {
      const token = match[0]
      if (token.length <= 120) found.add(token)
    }
  }
  return found
}

const candidates = new Set(['--font-serif', '--radius-lg', '--animate-ping', '--color-border'])
for (const token of collectCandidates()) candidates.add(token)

const entry = readFileSync(resolve(base, 'tailwind.orca.entry.css'), 'utf8')
const directives = extractDonorDirectives()
const compiler = await compile(`${entry}\n${directives}`, { base, onDependency() {} })
const css = compiler.build([...candidates]).replace(
  '--color-chat-composer-surface: var(--chat-composer-surface);',
  '--color-chat-composer-surface: var(--chat-composer-surface, var(--chat-canvas));',
)
const split = css.indexOf('@layer utilities {')
if (split === -1) throw new Error('Generated Orca CSS is missing @layer utilities block.')
if (withCritical) {
  writeFileSync(resolve(base, 'orca-native-chat.critical.css'),
    '/* Generated Orca theme, properties and base. Loaded with the board entry. */\n' + css.slice(0, split) + '\n')
}
writeFileSync(resolve(base, 'orca-native-chat.chat.css'),
  '/* Generated Orca utilities and chat rules. Loaded by OrcaComposer. */\n' + css.slice(split))
console.log(`orca:css generated chat=${Buffer.byteLength(css.slice(split))}B candidates=${candidates.size}`)
