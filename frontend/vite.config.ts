import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Le front appelle /api/... ; en dev, Vite redirige vers le backend FastAPI.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': 'http://localhost:8000',
    },
  },
})
