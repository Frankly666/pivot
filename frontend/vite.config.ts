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
      // SA-44 B1: stub @multica/* so Multica product components can mount without the monorepo.
      // Longer paths first so Vite matches specific stubs over package roots.
      '@multica/core/issues/config': path.resolve(__dirname, 'src/vendor/multica/stubs/core/issues/config.ts'),
      '@multica/core/issues/date': path.resolve(__dirname, 'src/vendor/multica/stubs/core/issues/date.ts'),
      '@multica/core/issues/canonical-id': path.resolve(__dirname, 'src/vendor/multica/stubs/core/issues/canonical-id.ts'),
      '@multica/core/issues/stores': path.resolve(__dirname, 'src/vendor/multica/stubs/core/issues/stores.ts'),
      '@multica/core/issues/comment-deletion': path.resolve(__dirname, 'src/vendor/multica/stubs/core/issues/comment-deletion.ts'),
      '@multica/core/issues/pinned-comments': path.resolve(__dirname, 'src/vendor/multica/stubs/core/issues/pinned-comments.ts'),
      '@multica/core/issues/run-steering': path.resolve(__dirname, 'src/vendor/multica/stubs/core/issues/run-steering.ts'),
      '@multica/core/issues': path.resolve(__dirname, 'src/vendor/multica/stubs/core/issues/index.ts'),
      '@multica/core/issue-statuses/hooks': path.resolve(__dirname, 'src/vendor/multica/stubs/core/issue-statuses/hooks.ts'),
      '@multica/core/issue-statuses': path.resolve(__dirname, 'src/vendor/multica/stubs/core/issue-statuses/index.ts'),
      '@multica/core/appearance': path.resolve(__dirname, 'src/vendor/multica/stubs/core/appearance.ts'),
      '@multica/core/types': path.resolve(__dirname, 'src/vendor/multica/stubs/core/types.ts'),
      '@multica/core/hooks': path.resolve(__dirname, 'src/vendor/multica/stubs/core/hooks.ts'),
      '@multica/core/paths': path.resolve(__dirname, 'src/vendor/multica/stubs/core/paths.ts'),
      '@multica/core/permissions': path.resolve(__dirname, 'src/vendor/multica/stubs/core/permissions.ts'),
      '@multica/core/shortcuts': path.resolve(__dirname, 'src/vendor/multica/stubs/core/shortcuts.ts'),
      '@multica/core/github': path.resolve(__dirname, 'src/vendor/multica/stubs/core/github.ts'),
      '@multica/core/config': path.resolve(__dirname, 'src/vendor/multica/stubs/core/config.ts'),
      '@multica/core/api': path.resolve(__dirname, 'src/vendor/multica/stubs/core/api.ts'),
      '@multica/core/workspace/hooks': path.resolve(__dirname, 'src/vendor/multica/stubs/core/workspace/hooks.ts'),
      '@multica/core/drafts/reply-annotation': path.resolve(__dirname, 'src/vendor/multica/stubs/core/drafts/reply-annotation.ts'),
      '@multica/core/attachments/image-sequence': path.resolve(__dirname, 'src/vendor/multica/stubs/core/attachments/image-sequence.ts'),
      'sonner': path.resolve(__dirname, 'src/vendor/multica/stubs/sonner.ts'),
      '@multica/ui/lib/utils': path.resolve(__dirname, 'src/vendor/multica/stubs/ui/lib/utils.ts'),
      '@multica/ui/lib/motion': path.resolve(__dirname, 'src/vendor/multica/stubs/ui/lib/motion.ts'),
      '@multica/ui/lib/clipboard': path.resolve(__dirname, 'src/vendor/multica/stubs/ui/lib/clipboard.ts'),
      '@multica/ui/icons': path.resolve(__dirname, 'src/vendor/multica/stubs/ui/icons.ts'),
      '@multica/ui/components/ui/button': path.resolve(__dirname, 'src/vendor/multica/stubs/ui/components/ui/button.tsx'),
      '@multica/ui/components/ui/card': path.resolve(__dirname, 'src/vendor/multica/stubs/ui/components/ui/card.tsx'),
      '@multica/ui/components/ui/tooltip': path.resolve(__dirname, 'src/vendor/multica/stubs/ui/components/ui/tooltip.tsx'),
      '@multica/ui/components/ui/dropdown-menu': path.resolve(__dirname, 'src/vendor/multica/stubs/ui/components/ui/dropdown-menu.tsx'),
      '@multica/ui/components/ui/alert-dialog': path.resolve(__dirname, 'src/vendor/multica/stubs/ui/components/ui/alert-dialog.tsx'),
      '@multica/ui/components/common/icon-button': path.resolve(__dirname, 'src/vendor/multica/stubs/ui/components/common/icon-button.tsx'),
      '@multica/ui/components/common/tooltip-hint': path.resolve(__dirname, 'src/vendor/multica/stubs/ui/components/common/tooltip-hint.tsx'),
      '@multica/ui/components/common/submit-button': path.resolve(__dirname, 'src/vendor/multica/stubs/ui/components/common/submit-button.tsx'),
      '@multica/ui/components/common/reaction-bar': path.resolve(__dirname, 'src/vendor/multica/stubs/ui/components/common/reaction-bar.tsx'),
      '@multica/ui/components/common/quick-emoji-picker': path.resolve(__dirname, 'src/vendor/multica/stubs/ui/components/common/quick-emoji-picker.tsx'),
      '@multica/ui/components/common/file-upload-button': path.resolve(__dirname, 'src/vendor/multica/stubs/ui/components/common/file-upload-button.tsx'),
    },
  },

  base: '/pivot2/',
  // Only the concrete Color/Mono icon modules are imported, so the aggregated
  // @lobehub/icons barrel (which needs the optional @lobehub/ui peer) is never resolved.
  // scripts/generateLobeIcons.mjs mirrors those seven modules into src/vendor/lobe-icons.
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
