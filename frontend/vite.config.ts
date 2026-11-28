import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// VITE_API_URL=/ — запросы идут на тот же адрес, что и страница, а dev-сервер передаёт их бэкенду.
// Так с телефона нужен только порт 5173, и не важно, какой IP у ноутбука.
const backend = process.env.BACKEND_URL ?? 'http://localhost:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { '/api': backend, '/verify': backend },
  },
})
