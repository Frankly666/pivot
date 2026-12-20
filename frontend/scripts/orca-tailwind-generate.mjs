// Rebuild the pinned Orca snapshot only when maintaining the donor styles.
// The live Pivot overrides in orca-native-chat.css load separately in the app.
import { compile } from '@tailwindcss/node'
import { execFileSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'

const base = resolve(import.meta.dirname, '../src/styles')
function snapshot(commit, suffix) {
  return execFileSync('git', ['show', commit + ':frontend/src/styles/orca-native-chat' + suffix], {
    cwd: base, encoding: 'utf8', maxBuffer: 2 ** 22,
  })
}

const donor = snapshot('5bf233e1594a11c013c0f220866f3c0ff7b0686e', '.css')
const release = snapshot('3d30177c2d3150a4f2a6eff97ef6b475e1437fda', '.generated.css')
// A whole-tree scan adds unrelated utilities and loses dynamically composed ones.
// Use the shipped class inventory, including its explicit theme variables.
const selectors = release.split('@layer utilities {')[1].split('@property --tw-animation-delay')[0]
const candidates = new Set(['--font-serif', '--radius-lg', '--animate-ping', '--color-border'])
for (const [, name] of selectors.matchAll(/\[data-orca-chat-portal\]\) \.((?:\\(?:[0-9a-f]{1,6} |.)|[\w\u0080-\uFFFF-])+)/g)) {
  candidates.add(name.replace(/\\([0-9a-f]{1,6} |.)/g, (_, value) =>
    value.length === 1 ? value : String.fromCodePoint(parseInt(value, 16))))
}
const entry = readFileSync(resolve(base, 'tailwind.orca.entry.css'), 'utf8')
const compiler = await compile(entry + '\n' + donor, { base, onDependency() {} })
const css = compiler.build([...candidates]).replace(
  '--color-chat-composer-surface: var(--chat-composer-surface);',
  '--color-chat-composer-surface: var(--chat-composer-surface, var(--chat-canvas));',
)
if (css !== release) throw new Error('Orca snapshot drifted. Check Tailwind and the pinned source before updating.')
const split = css.indexOf('@layer utilities {')
writeFileSync(resolve(base, 'orca-native-chat.critical.css'),
  '/* Generated Orca theme, properties and base. Loaded with the board entry. */\n' + css.slice(0, split) + '\n')
writeFileSync(resolve(base, 'orca-native-chat.chat.css'),
  '/* Generated Orca utilities and chat rules. Loaded by OrcaComposer. */\n' + css.slice(split))
