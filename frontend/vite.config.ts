import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 端口契约见 AGENTS.md §6.2：开发固定 34115 且不允许回退
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 34115,
    strictPort: true
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    target: 'chrome110'
  }
})
