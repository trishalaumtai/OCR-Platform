/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

/**
 * A production build must not talk to a public API over plain http: documents and session cookies
 * would travel unencrypted (and an https page would block it as mixed content). Local addresses
 * and relative URLs such as `/api` are fine.
 */
export function insecureApiUrl(url: string | undefined): boolean {
  if (!url || !/^http:\/\//i.test(url)) return false
  return !/^http:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(\/|$)/i.test(url)
}

// https://vite.dev/config/
export default defineConfig(({ command, mode }) => {
  const apiUrl = loadEnv(mode, process.cwd(), 'VITE_').VITE_API_BASE_URL
  if (command === 'build' && mode === 'production' && insecureApiUrl(apiUrl)) {
    throw new Error(
      `VITE_API_BASE_URL is ${apiUrl}: production builds need an https:// API address (or a relative one such as /api).`,
    )
  }
  return {
    plugins: [react(), tailwindcss()],
    test: {
      // Loads all dictionaries before the tests (Bahasa Melayu is lazy-loaded in the app).
      setupFiles: ['./src/test/setup.ts'],
    },
    optimizeDeps: {
      // Libraries the app only imports on demand (exports). Pre-bundling them when the dev server
      // starts avoids Vite reloading the page on first use, which would clear the in-memory session.
      include: ['docx', 'pdf-lib'],
    },
    server: {
      port: 5173,
      // Fail instead of silently moving to 5174, which the backend's CORS_ORIGINS would not allow.
      strictPort: true,
    },
  }
})
