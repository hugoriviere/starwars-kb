import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Le front appelle /api/... ; en dev, Vite redirige vers le backend FastAPI.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // 8010 : le port 8000 est occupé par Docker Desktop sur cette machine
      '/api': 'http://localhost:8010',
    },
  },
})
