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
const generated = path.resolve('src/styles/orca-native-chat.generated.css')
const utilityStart = css.indexOf('@layer utilities {')
if (utilityStart < 0) throw new Error('Orca generated CSS is missing the utilities layer')
const critical = css.slice(0, utilityStart) + '\n'
const chat = css.slice(utilityStart)
await fs.writeFile(generated, css)
await fs.writeFile(path.resolve('src/styles/orca-native-chat.critical.css'), `/* Generated Orca theme, properties and base. Loaded with the board entry. */\n${critical}`)
await fs.writeFile(path.resolve('src/styles/orca-native-chat.chat.css'), `/* Generated Orca utilities and chat rules. Loaded by OrcaComposer. */\n${chat}`)
console.log(`generated ${css.length} bytes from ${files.length} candidates; critical ${critical.length}; chat ${chat.length}`)
