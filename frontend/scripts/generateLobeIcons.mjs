/**
 * Generate src/vendor/lobe-icons/*.mjs from the concrete Color/Mono modules of
 * @lobehub/icons ^6.21. Relative imports (../style.mjs) are rewritten to the
 * installed package path so Vite never resolves the aggregated barrel's
 * optional @lobehub/ui peer. Run via npm dev/build/typecheck/preview scripts.
 */
import { mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const source = join(root, 'node_modules', '@lobehub', 'icons', 'es')
const dest = join(root, 'src', 'vendor', 'lobe-icons')
const marks = {
  ClaudeCode: 'Color', Codex: 'Color', Pi: 'Mono', Cursor: 'Mono',
  GeminiCLI: 'Color', OpenCode: 'Mono', Goose: 'Mono',
}
mkdirSync(dest, { recursive: true })
for (const [name, variant] of Object.entries(marks)) {
  const components = join(source, name, 'components')
  for (const file of readdirSync(components)) {
    if (file !== `${variant}.mjs`) continue
    const body = readFileSync(join(components, file), 'utf8')
      .replaceAll('../style.mjs', `../../../node_modules/@lobehub/icons/es/${name}/style.mjs`)
      .replaceAll('../../hooks/useFillId.mjs', '../../../node_modules/@lobehub/icons/es/hooks/useFillId.mjs')
      .replace(/\/\/# sourceMappingURL=.*$/m, '')
    writeFileSync(join(dest, `${name}-${variant}.mjs`), body)
  }
}
console.log(`generated ${Object.keys(marks).length} local Lobe icon modules in src/vendor/lobe-icons`)
