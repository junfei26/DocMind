import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

// 前端单测（工作单 P2-3 §3.2）：纯 Node/jsdom 环境，不依赖 Wails 运行时。
// 不启用 globals: true——测试显式 import { describe, it, expect, vi }（与 tsconfig 显式类型风格一致）。
export default defineConfig({
  plugins: [vue()],
  test: {
    environment: 'jsdom',
    include: ['src/**/*.spec.ts'],
    setupFiles: ['src/test/setup.ts'],
    restoreMocks: true,
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{ts,vue}'],
      exclude: ['src/types/**', 'src/test/**', '**/__tests__/**', '**/*.spec.ts']
    }
  }
})
