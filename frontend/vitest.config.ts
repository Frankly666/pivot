import { defineConfig } from 'vitest/config'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

export default defineConfig({
  resolve: {
    // Orca vendor: `@/` is Orca's renderer src root (read-only port of HEAD 29a39828).
    // Vite's alias is in vite.config.ts; Vitest uses its own config, so mirror it
    // here for the copied component modules the P0 dialog imports.
    alias: {
      // Orca imports the pre-v2 subpath. The installed v2 exports sha256 from sha2.js.
      '@noble/hashes/sha256': '@noble/hashes/sha2.js',
      '@': path.resolve(path.dirname(fileURLToPath(import.meta.url)), 'src/vendor/orca/src/renderer/src'),
    },
  },
  test: {
    include: ['tests/**/*.test.ts', 'tests/**/*.test.tsx'],
  },
  // The generated Lobe icon modules import their style constants from the
  // installed package; Vitest resolves those as normal node_modules paths.
  // No @lobehub/ui peer is pulled in (only concrete Color/Mono modules are used).
})
