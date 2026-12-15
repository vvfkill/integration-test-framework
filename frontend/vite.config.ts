import { fileURLToPath, URL } from 'node:url'
import { defineConfig, type Connect, type ProxyOptions } from 'vite'
import react from '@vitejs/plugin-react'
import tailwind from '@tailwindcss/vite'

const target = 'http://127.0.0.1:8080'
// Пропускаем только локальные запросы того же источника до переписывания Host и Origin.
const guard: Connect.NextHandleFunction = (req, res, next) => {
  const { host, origin } = req.headers
  if (
    !host ||
    !/^(127\.0\.0\.1|localhost):(5173|4173)$/.test(host) ||
    (origin && origin !== 'http://' + host) ||
    req.headers['sec-fetch-site'] === 'cross-site'
  ) {
    res.writeHead(403)
    res.end('Доступ запрещён')
    return
  }
  next()
}
const proxy: Record<string, ProxyOptions> = {
  '^/api(?:/|$)': {
    target,
    changeOrigin: true,
    followRedirects: false,
    configure(server) {
      // При возобновлении потока очередь может быть пустой до следующего подтверждения.
      // Отправляем заголовки сразу после того, как прокси скопирует их из ответа FastAPI.
      server.on('proxyRes', (response, _req, res) => {
        if (response.headers['content-type']?.startsWith('text/event-stream')) {
          queueMicrotask(() => {
            if (!res.headersSent && !res.destroyed) res.flushHeaders()
          })
        }
      })
      server.on('proxyReq', (request, req) => {
        if (req.headers.origin) request.setHeader('Origin', target)
      })
    },
  },
}
const common = { host: '127.0.0.1', strictPort: true, cors: false, proxy }
export default defineConfig({
  plugins: [
    react(),
    tailwind(),
    {
      name: 'local-origin',
      configureServer(server) {
        server.middlewares.use(guard)
      },
      configurePreviewServer(server) {
        server.middlewares.use(guard)
      },
    },
  ],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  server: { ...common, port: 5173 },
  preview: { ...common, port: 4173 },
})
