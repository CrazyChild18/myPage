import { defineConfig } from 'vite'
import uni from '@dcloudio/vite-plugin-uni'

const apiTarget = process.env.VITE_API_TARGET || 'http://127.0.0.1:25565'

export default defineConfig({
  plugins: [uni()],
  server: {
    host: '0.0.0.0',
    port: 5173,
    proxy: {
      '/api': {
        target: apiTarget,
        changeOrigin: true,
      },
      '/uploads': {
        target: apiTarget,
        changeOrigin: true,
      },
    },
  },
})
