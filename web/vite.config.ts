import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  resolve: { alias: { '@': new URL('./src', import.meta.url).pathname } },
  plugins: [react(), tailwindcss()],
  build: {
    license: { fileName: 'THIRD_PARTY_NOTICES.md' },
    rollupOptions: {
      output: {
        manualChunks: {
          charts: ['recharts'],
          primitives: ['radix-ui'],
          framework: ['react', 'react-dom/client'],
          router: ['@tanstack/react-router'],
        },
      },
    },
  },
})
