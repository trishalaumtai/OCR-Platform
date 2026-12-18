/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import fs from 'node:fs'
import path from 'node:path'
import { defineConfig, loadEnv, type Plugin } from 'vite'

/**
 * PDF.js needs its own files to draw every PDF faithfully: image decoders (`wasm/`: JPEG 2000,
 * JBIG2, colour profiles), the 14 standard fonts, character maps (Asian text) and ICC profiles.
 * Without them, pictures stored in those formats are left blank in the preview. They are copied
 * from the installed pdfjs-dist into `public/pdfjs/` (git-ignored), so they are served by this site
 * (no CDN) and always match the library's version.
 */
export const PDFJS_ASSETS = ['wasm', 'cmaps', 'standard_fonts', 'iccs'] as const

function pdfjsAssets(): Plugin {
  const copy = () => {
    const source = path.resolve('node_modules/pdfjs-dist')
    const target = path.resolve('public/pdfjs')
    const version = JSON.parse(fs.readFileSync(path.join(source, 'package.json'), 'utf8')).version
    const stamp = path.join(target, 'VERSION')
    if (fs.existsSync(stamp) && fs.readFileSync(stamp, 'utf8') === version) return
    fs.rmSync(target, { recursive: true, force: true })
    for (const dir of PDFJS_ASSETS) {
      fs.cpSync(path.join(source, dir), path.join(target, dir), { recursive: true })
    }
    fs.writeFileSync(stamp, version)
  }
  return { name: 'pdfjs-assets', configResolved: copy }
}

/**
 * A production build must not talk to a public API over plain http: documents and session cookies
 * would travel unencrypted (and an https page would block it as mixed content). Local addresses
 * and relative URLs such as `/api` are fine.
 */
export function insecureApiUrl(url: string | undefined): boolean {
  if (!url || !/^http:\/\//i.test(url)) return false
  return !/^http:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(\/|$)/i.test(url)
}

/**
 * `vite preview` answers every unknown address with the home page, so a tab still running an older
 * build that asks for one of its files after a deployment gets HTML instead of an error (finding
 * R2.1). Missing files under /assets/ get a plain 404, which the app reports as a new version.
 */
export function missingAssetsNotFound(): Plugin {
  return {
    name: 'missing-assets-404',
    configurePreviewServer(server) {
      const outDir = path.resolve(server.config.root, server.config.build.outDir)
      const prefix = `${server.config.base.replace(/\/$/, '')}/assets/`
      server.middlewares.use((req, res, next) => {
        const pathname = (req.url ?? '').split('?')[0]
        if (!pathname.startsWith(prefix)) return next()
        let relative: string
        try {
          relative = decodeURIComponent(pathname.slice(prefix.length))
        } catch {
          relative = ''
        }
        const file = path.resolve(outDir, 'assets', relative)
        const inside = file.startsWith(path.join(outDir, 'assets') + path.sep)
        if (relative && inside && fs.existsSync(file)) return next()
        res.statusCode = 404
        res.setHeader('Content-Type', 'text/plain; charset=utf-8')
        res.end('Not found')
      })
    },
  }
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
    plugins: [react(), tailwindcss(), pdfjsAssets(), missingAssetsNotFound()],
    test: {
      // Loads all dictionaries before the tests (Bahasa Melayu is lazy-loaded in the app).
      setupFiles: ['./src/test/setup.ts'],
    },
    server: {
      port: 5173,
      // Fail instead of silently moving to 5174, which the backend's CORS_ORIGINS would not allow.
      strictPort: true,
    },
  }
})
