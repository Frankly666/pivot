import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig, loadEnv, type ProxyOptions } from 'vite'
import react from '@vitejs/plugin-react'

const localDev = process.env.PIVOT_LOCAL_DEV === '1'
const env: Record<string, string> = localDev ? {} : loadEnv('PIVOT_', process.cwd(), '')
const API_BASE = process.env.PIVOT_API_BASE || env.PIVOT_API_BASE || 'http://127.0.0.1:8441'
const MAGPIE_WEB = process.env.PIVOT_MAGPIE_WEB || env.PIVOT_MAGPIE_WEB || 'http://127.0.0.1:3430'

/** The checked-in Orca and Multica CSS is already precompiled. Remove only the
 * Tailwind build directives that browsers ignore, leaving all runtime at-rules
 * and the generated declarations intact. */
export const PRECOMPILED_CSS_DIRECTIVES = ['source', 'config', 'theme', 'custom-variant', 'utility', 'apply'] as const
export function stripPrecompiledCssDirectives(root: { walkAtRules: (visit: (rule: { name: string; remove: () => void }) => void) => void }) {
  root.walkAtRules((rule) => {
    if ((PRECOMPILED_CSS_DIRECTIVES as readonly string[]).includes(rule.name)) rule.remove()
  })
}
const precompiledCssDirectivesPlugin = {
  postcssPlugin: 'pivot-strip-precompiled-css-directives',
  Once: stripPrecompiledCssDirectives,
}

/**
 * Dev / preview proxy. Two shapes are proxied to the kernel, so the page can reach the real API:
 *   - `/pivot2/api/*` — the production path, which is what the page requests by default (base `/pivot2/`);
 *   - `/api/*` — used when `VITE_PIVOT_API_BASE=/api/v1` makes the transport call the root API path.
 * The proxy rewrites the leading prefix away so the kernel still sees `/api/v1/user/...`.
 *
 * Same-origin Magpie workbench (mirrors deploy/integrated.local.conf):
 *   - `/magpie/*` → Magpie web root on 3430
 *   - `/_magpie/*` → official sign-in endpoints on 3430
 */
function apiProxy(): Record<string, ProxyOptions> {
  const stripFrameGuards: NonNullable<ProxyOptions['configure']> = (proxy) => {
    proxy.on('proxyRes', (proxyRes) => {
      delete proxyRes.headers['x-frame-options']
      // Match deploy/integrated.local.conf: allow same-origin iframe embedding only.
      proxyRes.headers['content-security-policy'] = "frame-ancestors 'self'"
    })
  }

  const api = { target: API_BASE, changeOrigin: false, ws: localDev }
  const routes: Record<string, ProxyOptions> = {
    '/pivot2/api': { ...api, rewrite: (path) => path.slice('/pivot2'.length) },
    '/api': api,
  }
  // Never forward a local session to an unrelated service on the default port.
  if (localDev && !process.env.PIVOT_MAGPIE_WEB) return routes

  return {
    ...routes,
    '/_magpie': {
      target: MAGPIE_WEB,
      changeOrigin: true,
      cookiePathRewrite: { '/': '/magpie/' },
      configure: stripFrameGuards,
    },
    '/magpie': {
      target: MAGPIE_WEB,
      changeOrigin: true,
      rewrite: (path) => {
        const rest = path.slice('/magpie'.length)
        return rest.length === 0 ? '/' : rest
      },
      cookiePathRewrite: { '/': '/magpie/' },
      configure: stripFrameGuards,
    },
  }
}

const __dirname = path.dirname(fileURLToPath(import.meta.url))

export default defineConfig({
  envDir: localDev ? false : undefined,
  resolve: {
    // Vendored components and donor packages (radix-ui, react-i18next)
    // live under different node_modules copies. Rollup would otherwise bundle a
    // SECOND react with its own null dispatcher into the lazy stage chunk; a hook
    // from that copy throws "Cannot read properties of null (reading 'useState')".
    // Vite's dedupe forces every `react` import to the app's one copy.
    dedupe: ['react', 'react-dom', 'react/jsx-runtime', 'react/jsx-dev-runtime', 'react-dom/client'],
    alias: {
      // Orca imports the pre-v2 subpath. The installed v2 exports sha256 from sha2.js.
      '@noble/hashes/sha256': '@noble/hashes/sha2.js',
      // Vendor: `@/` is the donor renderer src root (read-only port of HEAD 29a39828).
      '@': path.resolve(__dirname, 'src/vendor/orca/src/renderer/src'),
    },
  },

  base: '/pivot2/',
  // Tailwind 4 utilities are checked in as generated CSS (see main.tsx /
  // scripts/orca-tailwind-generate.mjs); no build-time donor-tree scan.
  plugins: [react()],
  css: { postcss: { plugins: [precompiledCssDirectivesPlugin] } },
  define: {
    __PIVOT_API_BASE__: JSON.stringify('/pivot2/api/v1'),
  },
  server: {
    host: '127.0.0.1',
    port: 4174,
    proxy: apiProxy(),
  },
  preview: {
    host: '127.0.0.1',
    port: 4174,
    proxy: apiProxy(),
  },
})
