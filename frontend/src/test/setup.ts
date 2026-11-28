// 全局清理：只做恢复 mock，不注入全局变量（工作单 P2-3 §3.2）。
// Pinia 由各测试用 setActivePinia(createPinia()) 自行隔离。
import { afterEach, vi } from 'vitest'

afterEach(() => {
  vi.restoreAllMocks()
})
