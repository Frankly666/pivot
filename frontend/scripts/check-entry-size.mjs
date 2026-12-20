/** Count only the entry and its immediate preloads. Vite may emit large async
 * highlighters and terminal chunks that the board never requests. */
import { readdirSync, readFileSync } from 'node:fs'
import { gzipSync } from 'node:zlib'
import { resolve } from 'node:path'

const dist = resolve(process.argv[2] || 'dist')
const html = readFileSync(resolve(dist, 'index.html'), 'utf8')
const resources = new Set()
for (const [tag] of html.matchAll(/<(?:link|script)\b[^>]*>/gi)) {
  if (!/\b(?:rel=["'](?:modulepreload|stylesheet)["']|type=["']module["'])/.test(tag)) continue
  const asset = tag.match(/(?:href|src)=["']\/pivot2\/(assets\/[\w.-]+\.(?:js|css))["']/)?.[1]
  if (asset) resources.add(asset)
}
for (const [extension, limitKiB] of [['css', 120], ['js', 420]]) {
  const files = [...resources].filter(file => file.endsWith('.' + extension))
  if (!files.length) throw new Error('Check Vite entry paths for ' + extension)
  const bytes = files.reduce((total, path) => total + gzipSync(readFileSync(resolve(dist, path))).length, 0)
  console.log(`Entry ${extension} · ${files.length} files · ${(bytes / 1024).toFixed(1)} KiB gzip · limit ${limitKiB} KiB`)
  if (bytes > limitKiB * 1024) process.exitCode = 1
}

const assetsDir = resolve(dist, 'assets')
let largestLazyCss = { file: '', bytes: 0 }
for (const name of readdirSync(assetsDir)) {
  if (!name.endsWith('.css') || resources.has(`assets/${name}`)) continue
  const bytes = gzipSync(readFileSync(resolve(assetsDir, name))).length
  if (bytes > largestLazyCss.bytes) largestLazyCss = { file: name, bytes }
}
if (largestLazyCss.file) {
  const limitKiB = 160
  console.log(`Largest lazy css · ${largestLazyCss.file} · ${(largestLazyCss.bytes / 1024).toFixed(1)} KiB gzip · limit ${limitKiB} KiB`)
  if (largestLazyCss.bytes > limitKiB * 1024) process.exitCode = 1
}
