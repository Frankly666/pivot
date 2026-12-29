// Run "npm run --silent vendor:graph > graph.json" in frontend/. Discovery only.
import { execFileSync } from 'node:child_process'
import { globSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, relative, resolve, sep } from 'node:path'
import { build } from 'vite'

const root = process.cwd()
const local = id => relative(root, id).split(sep).join('/')
const vendor = file => file.startsWith('src/vendor/')
const modules = {}
await build({
  configLoader: 'runner',
  logLevel: 'warn',
  build: { write: false },
  plugins: [{
    name: 'pivot-vendor-graph',
    generateBundle() {
      for (const id of this.getModuleIds()) {
        if (!local(id).startsWith('src/')) continue
        const info = this.getModuleInfo(id)
        modules[local(id)] = {
          imports: info.importedIds.map(local).sort(),
          lazy: info.dynamicallyImportedIds.map(local).sort(),
        }
      }
    },
  }],
})

// Keep type-only imports and Vitest fixtures. Treat vendored sources as
// dependencies, never as implicit app roots just because they are under src/.
const temp = mkdtempSync(join(tmpdir(), 'pivot-graph-'))
function typeClosure(files = []) {
  const config = join(temp, 'tsconfig.json')
  writeFileSync(config, JSON.stringify({
    extends: resolve('tsconfig.app.json'),
    include: [resolve('src'), resolve('tests')],
    exclude: [resolve('src/vendor/**')],
    compilerOptions: { typeRoots: [resolve('node_modules/@types'), resolve('node_modules')] },
    files,
  }))
  return execFileSync(resolve('node_modules/.bin/tsc'), ['-p', config, '--listFilesOnly'], {
    encoding: 'utf8', maxBuffer: 8 * 1024 ** 2,
  }).trim().split(/\r?\n/).map(local).filter(vendor).sort()
}
try {
  const app = typeClosure()
  const roots = new Set([...app, ...Object.keys(modules)])
  const tests = globSync('src/**/*.{test,spec}.{ts,tsx}')
    .filter(file => roots.has(file.split(sep).join('/').replace(/\.(test|spec)\./, '.')))
    .map(file => resolve(file))
  const withUpstreamTests = typeClosure(tests)
  console.log(JSON.stringify({ modules, app, withUpstreamTests }, null, 2))
} finally {
  rmSync(temp, { recursive: true, force: true })
}
