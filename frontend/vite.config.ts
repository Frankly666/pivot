import { defineConfig, loadEnv, type ProxyOptions } from 'vite'
import react from '@vitejs/plugin-react'

const env = loadEnv('PIVOT_', process.cwd(), '')
const API_BASE = process.env.PIVOT_API_BASE || env.PIVOT_API_BASE || 'http://127.0.0.1:8441'
const MAGPIE_WEB = process.env.PIVOT_MAGPIE_WEB || env.PIVOT_MAGPIE_WEB || 'http://127.0.0.1:3430'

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

  return {
    '/pivot2/api': { target: API_BASE, changeOrigin: false, rewrite: (path) => path.slice('/pivot2'.length) },
    '/api': { target: API_BASE, changeOrigin: false },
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

export default defineConfig({
  base: '/pivot2/',
  // Only the concrete Color/Mono icon modules are imported, so the aggregated
  // @lobehub/icons barrel (which needs the optional @lobehub/ui peer) is never resolved.
  // scripts/generateLobeIcons.mjs mirrors those seven modules into src/vendor/lobe-icons.
  plugins: [react()],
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
