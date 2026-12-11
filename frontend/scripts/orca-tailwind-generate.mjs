/* Regenerate src/styles/orca-native-chat.generated.css from Orca's vendored
 * native-chat component tree. Uses the same compile/scanner API as
 * @tailwindcss/vite (Tailwind 4 CSS-first), with the CSS entry's own @config
 * (`important` = chat host selector) and @source paths. Run from frontend/. */
import { compile } from '@tailwindcss/node'
import { Scanner } from '@tailwindcss/oxide'
import fs from 'node:fs/promises'
import path from 'node:path'
const cssPath = path.resolve('src/styles/tailwind.orca.entry.css')
const src = await fs.readFile(cssPath, 'utf8')
const compiler = await compile(src, {
  from: undefined, base: path.dirname(cssPath), shouldRewriteUrls: true, onDependency: () => {},
})
const sources = [
  ...(compiler.root === 'none' ? [] : compiler.root === null
    ? [{ base: process.cwd(), pattern: '**/*', negated: false }]
    : [{ ...compiler.root, negated: false }]),
  ...compiler.sources,
]
const files = new Scanner({ sources }).scan()
const css = compiler.build([...files])
await fs.writeFile(path.resolve('src/styles/orca-native-chat.generated.css'), css)
console.log(`generated ${css.length} bytes from ${files.length} candidates`)
