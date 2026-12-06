import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const apiTarget = loadEnv(mode, '.', 'API_TARGET').API_TARGET || 'http://127.0.0.1:8010'
  const proxy = { '/api': apiTarget }
  return { plugins: [react()], server: { proxy }, preview: { proxy } }
})
