import { defineConfig } from 'vitest/config'

export default defineConfig({
  resolve: {
    alias: {
      // Orca imports the pre-v2 subpath. The installed v2 exports sha256 from sha2.js.
      '@noble/hashes/sha256': '@noble/hashes/sha2.js',
      '@noble/hashes/hkdf': '@noble/hashes/hkdf.js',
    },
  },
  test: {
    include: ['tests/**/*.test.ts', 'tests/**/*.test.tsx'],
  },
})
