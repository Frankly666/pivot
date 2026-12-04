import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

const env = loadEnv('PIVOT_', process.cwd(), '')
const API_BASE = process.env.PIVOT_API_BASE || env.PIVOT_API_BASE || 'http://127.0.0.1:8441'

export default defineConfig({
  base: '/pivot2/',
  plugins: [react()],
  define: {
    __PIVOT_API_BASE__: JSON.stringify('/pivot2/api/v1'),
  },
  server: {
    host: '127.0.0.1',
    port: 4174,
    proxy: {
      '/api': {
        target: API_BASE,
        changeOrigin: true,
      },
    },
  },
  preview: {
    host: '127.0.0.1',
    port: 4174,
    proxy: {
      '/api': {
        target: API_BASE,
        changeOrigin: true,
      },
    },
  },
})
