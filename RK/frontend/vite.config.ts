import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { resolve } from 'path'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': resolve(__dirname, 'src')
    }
  },
  server: {
    port: 3000,
    host: '0.0.0.0',
    open: true,
    proxy: {
      '/api': { target: 'http://localhost:18080', changeOrigin: true },
      '/heiyan': { target: 'http://localhost:18080', changeOrigin: true },
      '/ws': { target: 'ws://localhost:18080', ws: true, changeOrigin: true },
      '/uploads': { target: 'http://localhost:18080', changeOrigin: true },
      '/work_uploads': { target: 'http://localhost:18080', changeOrigin: true },
      '/outputs': { target: 'http://localhost:18080', changeOrigin: true }
    }
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    chunkSizeWarningLimit: 1500
  }
})
