import { defineConfig } from 'vitest/config'

export default defineConfig({
  test: {
    include: ['tests/**/*.test.ts', 'tests/**/*.test.tsx'],
  },
  // The generated Lobe icon modules import their style constants from the
  // installed package; Vitest resolves those as normal node_modules paths.
  // No @lobehub/ui peer is pulled in (only concrete Color/Mono modules are used).
})
