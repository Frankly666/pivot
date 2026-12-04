import { defineConfig, loadEnv, type ProxyOptions } from 'vite'
import react from '@vitejs/plugin-react'

const env = loadEnv('PIVOT_', process.cwd(), '')
const API_BASE = process.env.PIVOT_API_BASE || env.PIVOT_API_BASE || 'http://127.0.0.1:8441'

/**
 * Dev / preview proxy. Two shapes are proxied to the kernel, so the page can reach the real API:
 *   - `/pivot2/api/*` — the production path, which is what the page requests by default (base `/pivot2/`);
 *   - `/api/*` — used when `VITE_PIVOT_API_BASE=/api/v1` makes the transport call the root API path.
 * The proxy rewrites the leading prefix away so the kernel still sees `/api/v1/user/...`.
 */
function apiProxy(): Record<string, ProxyOptions> {
  return {
    '/pivot2/api': { target: API_BASE, changeOrigin: true, rewrite: (path) => path.slice('/pivot2'.length) },
    '/api': { target: API_BASE, changeOrigin: true },
  }
}

export default defineConfig({
  base: '/pivot2/',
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
