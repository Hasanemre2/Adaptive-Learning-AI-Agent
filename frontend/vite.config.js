import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// During development, /api requests go to the FastAPI backend.
// Override the address with BACKEND_URL=http://localhost:XXXX npm run dev
const backendUrl = process.env.BACKEND_URL ?? 'http://localhost:8010'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { '/api': backendUrl },
  },
})
