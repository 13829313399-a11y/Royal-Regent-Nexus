import tailwindcss from '@tailwindcss/vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'
import { defineConfig, loadEnv, type ViteDevServer } from 'vite'
import { imageTranslationPlugin } from './scripts/vite-image-translation'
import { mainlandInvoicePlugin } from './scripts/vite-mainland-invoice'
import { qaEpWpsPlugin } from './scripts/vite-qa-ep-wps'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  return {
    // Isolated QA apps may share node_modules, but must not replace this
    // server's optimized dependency files while it is running.
    cacheDir: fileURLToPath(new URL('./.local-dev/vite-cache', import.meta.url)),
    // The standalone apps and local QA reports are not entry points for this SPA.
    optimizeDeps: { entries: ['index.html'] },
    plugins: [vue(), tailwindcss(), imageTranslationPlugin(), mainlandInvoicePlugin(), qaEpWpsPlugin(), {
      name: 'office-connection-boundary',
      configureServer(server: ViteDevServer) {
        server.middlewares.use((req, res, next) => {
          const url = req.url ?? ''
          if (url.startsWith('/office')) {
            try {
              const path = url.split('?')[0] ?? ''
              const decoded = decodeURIComponent(path)
              const staticAsset = /^\/office\/(?:[^/?]+\/)?(?:web-apps|sdkjs|fonts|core-fonts|dictionaries|healthcheck)(?:\/|$)/.test(path)
              const dynamic = /^\/office\/(?:[^/?]+\/)?(?:doc|cache|downloadas|savefile|printfile|downloadfile|upload)\//.test(path)
              if ((!staticAsset && decoded !== path) || decoded.includes('%') || decoded.includes('\\') || decoded.includes('//') || decoded.split('/').some(p => p === '.' || p === '..') || (!staticAsset && !dynamic) ||
                  (/[?&](?:EIO|transport)=/i.test(url) && !/^\/office\/(?:[^/?]+\/)?doc\/[^/?]+\/c\/?$/.test(path))) {
                res.statusCode = 403; res.end('Invalid document connection path'); return
              }
            } catch { res.statusCode = 403; res.end(); return }
          }
          next()
        })
      },
    }],
    server: {
      fs: {
        // Keep Vite's default private-file exclusions alongside the factory registers.
        deny: [
          '.env', '.env.*', '*.{crt,pem,key,p12,pfx,cer,der}', '.npmrc', '.yarnrc.yml', '**/.git/**',
          '**/.local-dev/**/*.db*', '**/.local-dev/*.db*', '**/.local-dev/*.{png,py,cjs,err,out,xlsx}',
          '**/shipping_code_mappings/**', '**/code-mappings-*.json',
        ],
      },
      // Runtime and test artifacts are not frontend sources. Ignore locked
      // temporary files and previews that could crash or reload the dev server.
      watch: {
        ignored: [
          '**/backend/data/**',
          '**/outputs/**',
          '**/.tmp/**',
          '**/.tmp-tests/**',
          '**/.local-dev/**',
          '**/refs/**',
          '**/backend/.pytest-tmp*/**',
          '**/dist/**',
          '**/*.tmpdir/**',
          '**/.*.tmpdir/**',
        ],
      },
      proxy: {
        ...(env.ONLYOFFICE_DEV_PROXY_TARGET ? {
          '^/office/(?:[^/?]+/)?(?:doc|cache|downloadas|savefile|printfile|downloadfile|upload)/': {
            target: env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
            changeOrigin: false,
            ws: true,
          },
          '/office': {
            target: env.ONLYOFFICE_DEV_PROXY_TARGET,
            changeOrigin: true,
            ws: false,
            rewrite: (path: string) => path.replace(/^\/office/, ''),
            headers: {
              'X-Forwarded-Host': env.ONLYOFFICE_DEV_PUBLIC_HOST || '127.0.0.1:5173/office',
              'X-Forwarded-Proto': 'http',
            },
          },
        } : {}),
        '/api/qc-mobile': {
          target: env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
          changeOrigin: false,
        },
        '/api': {
          target: env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
      },
    },
    preview: {
      proxy: {
        '/api': {
          target: env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
      },
    },
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
  }
})
