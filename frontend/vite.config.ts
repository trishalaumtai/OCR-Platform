/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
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
})
