import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import tailwind from '@tailwindcss/vite'

import { shipmentGateway } from '../shipmentGateway'
const fixture = shipmentGateway(true)
export default defineConfig({
  plugins: [
    vue(),
    tailwind(),
    {
      name: 'synthetic-shipment-read-only-api',
      transformIndexHtml(html, ctx) {
        const match = ctx.originalUrl?.match(/^\/api\/indonesia-shipping\/(huaxing|huadeng)\/app\//)
        if (!match) return html
        return [
          {
            tag: 'meta',
            attrs: { name: 'nexus-shipping-base', content: '/api/indonesia-shipping/' + match[1] + '/app/' },
            injectTo: 'head-prepend',
          },
        ]
      },
      configureServer(server) {
        server.middlewares.use((req, res, next) => {
          const url = new URL(req.url || '/', 'http://localhost')
          const match = url.pathname.match(/^\/api\/indonesia-shipping\/(huaxing|huadeng)\/app\/(.*)$/)
          if (match && !match[2].startsWith('api/')) return next()
          if (match) url.pathname = '/' + match[2]
          if (!url.pathname.startsWith('/api/')) return next()
          res.setHeader('Content-Type', 'application/json; charset=utf-8')
          res.setHeader('Cache-Control', 'no-store')
          const send = (data: unknown, status = 200, delay = 0) =>
            setTimeout(() => {
              res.statusCode = status
              res.end(JSON.stringify(data))
            }, delay)
          if (req.method !== 'GET') return send({ error: '隔离回归环境禁止写入' }, 405)
          if (match && url.pathname === '/api/session')
            return send({
              nexus: true,
              identity: 'fixture-' + match[1],
              factoryId: match[1],
              displayName: '合成验收账号',
              token: '',
              userbqrpower: '111111111',
              usereditpower: match[1] === 'huadeng' ? '000000000' : '111111111',
            })
          if (url.pathname === '/api/material-alerts/stats')
            return send({ pending_critical: 0, pending_warning: 0, pending_normal: 0, pending_total: 0 })
          const local = new URL(url)
          local.pathname = local.pathname.slice(4)
          const result = fixture.request('GET', local)
          for (const [key, value] of Object.entries(result.headers)) res.setHeader(key, value)
          return send(result.data, result.status, local.pathname === '/materials/by-ids' ? 350 : 0)
        })
      },
    },
  ],
  server: { host: '127.0.0.1', port: 5196, strictPort: true },
})
