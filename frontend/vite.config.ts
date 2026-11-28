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
      // 本地开发：Vite(:3000) 把接口转到本机 Flask
      '/api': {
        target: 'http://localhost:18080',
        changeOrigin: true
      },
      '/heiyan': {
        target: 'http://localhost:18080',
        changeOrigin: true
      },
      '/ws': {
        target: 'ws://localhost:18080',
        ws: true,
        changeOrigin: true
      },
      '/uploads': {
        target: 'http://localhost:18080',
        changeOrigin: true
      },
      '/work_uploads': {
        target: 'http://localhost:18080',
        changeOrigin: true
      },
      '/outputs': {
        target: 'http://localhost:18080',
        changeOrigin: true
      }
    }
  },
  build: {
    outDir: 'dist',
    chunkSizeWarningLimit: 1500
  }
})
