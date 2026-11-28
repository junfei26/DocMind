# 工作单 P2-3 · 前端质量门禁（eslint + vitest）

| 项 | 值 |
| --- | --- |
| 任务 | P2-3（`docs/backlog.md`） |
| 现状 | 前端**零 lint、零单测**；`verify.ps1` 里两条 `[SKIP]` 占位（「M1 接入」）；`frontend/wailsjs/` 被 gitignore 但 `tsconfig` 与 `api/*.ts` 依赖它 → **新克隆上 typecheck 必挂**，门禁靠历史产物才绿 |
| 预估改动 | 前端 12 文件（配置 4 + 测试 4 + 组件/store 小改 2 + package/lock 2）+ 脚本 2 + 文档 2 |
| 验收人 | lead（提交前必须贴 `verify.ps1` 汇总，§8.4-29） |

---

## 0. 契约先行（先改 AGENTS.md，再写代码）

### 0.1 生成物入库：`frontend/wailsjs/` 从忽略改为提交

现状是"生成物不入库"，导致两个问题：

1. 新克隆/CI 没有 `wailsjs`，而 `api/binding.ts`、`api/events.ts`、`tsconfig.include` 都引用它 → `npm run typecheck` 直接失败；
2. 单元测试要 mock Wails 运行时，文件不存在时模块解析也会失败。

对比过三条路：

| 方案 | 结论 |
| --- | --- |
| A. 提交生成物 + 门禁做"重新生成后无 diff"校验 | **采用**：一次解决 typecheck/测试/新克隆，且漂移可发现 |
| B. typecheck 前单独生成绑定 | ❌ 不可行：`wails generate module` 是生成**新项目模块**，不是绑定；绑定只在 `wails build`/`dev` 时产生 |
| C. vitest alias 到手写 stub | ❌ 只救测试，救不了 typecheck |

**契约改动**：
- §3 目录树：`frontend/wailsjs` 注释改为「⚠ Wails 生成物，入库但禁止手改」；
- §3.1 表格：`frontend/wailsjs/**` 的"唯一写入方"仍是生成器，但**允许提交**；
- 新增约束：修改 Go 绑定/DTO 后必须重新 `wails build` 并提交 `wailsjs` 变更，否则门禁 `frontend: wailsjs up-to-date` 失败。

### 0.2 质量门禁口径

- Lint：**0 error、0 warning**（§9.2 第 7 步原口径）。
- 单测：`src/**/*.spec.ts` 全过；**不做覆盖率阈值**（避免为凑数写空测试），但生成覆盖率报告供人工查看。
- 两条 `[SKIP]` 删除，改为真实步骤。

---

## 1. 目标与验收故事

- `npm run lint` 能拦住 `any`、未使用变量、Vue 模板低级错误。
- `npm run test` 在**没有 Wails 运行时**的纯 Node 环境跑通组件与 store 测试。
- 新克隆执行 `verify.ps1` 也能绿（typecheck 不再依赖历史 `wailsjs`）。
- 回归测试覆盖 P2-1b 修过的"切换会话产生幽灵消息"bug，防止再次退化。

---

## 2. 范围

### 2.1 新建

| 文件 | 职责 |
| --- | --- |
| `frontend/eslint.config.js` | ESLint 9 flat config（vue + ts） |
| `frontend/vitest.config.ts` | jsdom 环境、`src/**/*.spec.ts`、setup 文件 |
| `frontend/src/test/setup.ts` | 全局清理（`vi.restoreAllMocks`、Pinia 重置） |
| `frontend/src/components/__tests__/CitationCard.spec.ts` | 引用卡片 |
| `frontend/src/components/__tests__/Composer.spec.ts` | 输入框 |
| `frontend/src/stores/__tests__/chat.store.spec.ts` | 消息加载 / 切换会话 / 事件 |
| `frontend/src/stores/__tests__/sessions.store.spec.ts` | 会话列表 CRUD |

### 2.2 修改

| 文件 | 改动 |
| --- | --- |
| `frontend/package.json` | 新增 `lint` / `test` / `test:coverage` 脚本与 devDependencies（精确版本，不写 `^`） |
| `frontend/package-lock.json` | `npm install` 生成 |
| `frontend/src/App.vue` | 仅在 lint 报错时做最小修正（如未使用变量、`v-html` 之类），不做重构 |
| `frontend/src/**`（少量） | 修 lint 首跑暴露的真实问题；**禁止顺手格式化整仓** |
| `scripts/verify.ps1` | 删两条 SKIP，加 eslint / vitest / wailsjs 同步校验 |
| `.gitignore` | 去掉 `frontend/wailsjs/` |
| `AGENTS.md` | §3 / §3.1 生成物入库说明 |
| `docs/backlog.md` | P2-3 指向本单 |

---

## 3. 配置细节（照抄）

### 3.1 ESLint（flat config）

依赖（实现时按当日最新稳定版**精确锁定**）：

```
eslint 9.x
@eslint/js
typescript-eslint 8.x
eslint-plugin-vue 10.x
vue-eslint-parser
globals
```

`eslint.config.js` 结构：

```js
import js from '@eslint/js'
import pluginVue from 'eslint-plugin-vue'
import tseslint from 'typescript-eslint'
import globals from 'globals'

export default tseslint.config(
  { ignores: ['dist/**', 'wailsjs/**', 'node_modules/**', 'src/types/generated.ts'] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  ...pluginVue.configs['flat/recommended'],
  {
    files: ['**/*.vue'],
    languageOptions: { parserOptions: { parser: tseslint.parser } }
  },
  {
    files: ['**/*.{ts,vue}'],
    languageOptions: { globals: { ...globals.browser } },
    rules: {
      '@typescript-eslint/no-explicit-any': 'error', // AGENTS §4.4：禁止 any
      'vue/multi-word-component-names': 'off',       // App.vue / Composer.vue 是既有命名
      'vue/max-attributes-per-line': 'off'           // 与现有模板风格冲突，不引入格式化噪声
    }
  }
)
```

- 不对 `.js` 配置强制 TS 规则；`eslint.config.js` 自身用 `globals.node`。
- 若首跑报出既有代码问题：优先**小改代码**，不要用 `eslint-disable` 大面积压；确需压制必须写原因。

### 3.2 Vitest

依赖：`vitest` 3.x、`@vue/test-utils` 2.x、`jsdom`、`@vitest/coverage-v8`（与 vitest 同主版本）。

`vitest.config.ts`：

```ts
import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  test: {
    environment: 'jsdom',
    include: ['src/**/*.spec.ts'],
    setupFiles: ['src/test/setup.ts'],
    restoreMocks: true,
    coverage: { provider: 'v8', include: ['src/**/*.{ts,vue}'], exclude: ['src/types/**'] }
  }
})
```

- **不引入 `globals: true`**：测试里显式 `import { describe, it, expect, vi } from 'vitest'`，与 `tsconfig` 的显式类型风格一致。
- setup 只做清理：`afterEach(() => { vi.restoreAllMocks() })`；Pinia 由各测试 `setActivePinia(createPinia())`。

### 3.3 测试隔离（关键）

组件/store 通过 `src/api/binding.ts`、`src/api/events.ts` 访问 Wails；测试**只 mock 这两个模块**，不加载真实运行时：

```ts
const api = vi.hoisted(() => ({
  ask: vi.fn(), cancelAsk: vi.fn(), listMessages: vi.fn(), listSessions: vi.fn(),
  createSession: vi.fn(), renameSession: vi.fn(), deleteSession: vi.fn(),
  revealInExplorer: vi.fn(), openFile: vi.fn()
}))
vi.mock('../../../api/binding', () => ({ api }))
```

`events` 用 `vi.hoisted` 的 handler 表模拟 `on()`，测试里按事件名手动派发。

---

## 4. 测试用例（最低要求）

### 4.1 `CitationCard.spec.ts`

| 用例 | 断言 |
| --- | --- |
| 渲染 | `[1]`、文件名、locator、`82%`、snippet、`rel_path` 都在 |
| 定位 | 点「定位」→ `api.revealInExplorer(abs_path)` 调用一次 |
| 打开 | 点「打开」→ `api.openFile(abs_path)` 调用一次 |
| 失败提示 | mock reject → 渲染错误文本，不抛出未捕获异常 |

### 4.2 `Composer.spec.ts`

| 用例 | 断言 |
| --- | --- |
| Enter 发送 | 输入 `  问题  ` + Enter → emit `send` 参数为 `问题`，输入框清空 |
| Shift+Enter | 只换行，不 emit |
| 空白 | 纯空格时发送按钮 disabled，Enter 不 emit |
| disabled | 禁用时 Enter 不 emit |
| pending | 显示「停止」按钮，点击 emit `cancel`；不显示发送按钮 |

### 4.3 `chat.store.spec.ts`

| 用例 | 断言 |
| --- | --- |
| 加载历史 | `listMessages` 返回 user/assistant → 映射为本地消息，`finish_reason=cancelled` 视为 `done`，`citations=null` 归一为 `[]` |
| **切换会话不产生幽灵消息（回归）** | 会话 A 流式中切到 B：清空缓冲后派发 A 的 `chat:done` → B 的 `messages` 长度不变 |
| 事件缓冲 | 先派发 `chat:delta`（id 未知）再 `api.ask` 返回同 id → 文本回填不丢 |
| 提问带会话 | `api.ask` 收到 `(q, [], 0, activeId)`；`pending` 先 true 后由 `chat:done` 复位 |

### 4.4 `sessions.store.spec.ts`

| 用例 | 断言 |
| --- | --- |
| 空列表 | `listSessions` 返回 `[]` → 调 `createSession` 并设 activeId |
| 删除当前 | 删除后 `refresh` 选中剩余第一条；删光则新建 |
| 重命名 | 调 `renameSession` 并刷新列表 |
| 错误 | `listSessions` reject → `error` 有值、不抛出 |

---

## 5. `scripts/verify.ps1` 改动

1. 在 `frontend: npm install` 之后、`typecheck` 之前无新增步骤（保持顺序）。
2. 在 npm 块内新增：

```powershell
Invoke-Step 'frontend: eslint' {
    Push-Location (Join-Path $root 'frontend'); npm run lint; Pop-Location
}
Invoke-Step 'frontend: vitest' {
    Push-Location (Join-Path $root 'frontend'); npm run test; Pop-Location
}
```

3. 删除两行 `Skip-Step 'frontend: eslint'` / `Skip-Step 'frontend: vitest'`。
4. `wails build` 之后新增生成物同步校验（防止绑定漂移）：

```powershell
Invoke-Step 'frontend: wailsjs up-to-date' {
    Push-Location $root
    git diff --exit-code -- frontend/wailsjs
    Pop-Location
}
```

   > 若 `wails build` 重新生成的文件与入库版本有差异，此步失败并提示"提交 wailsjs 生成物"。
   > 该检查只在工作区干净时可靠；CI 上 `wails build` 后跑即可，本地未提交改动会先被 git 感知，属预期。

5. 期望汇总从 **14 通过 / 6 跳过** 变为 **17 通过 / 4 跳过**（剩余：golangci-lint、govulncheck、pip-audit、pnpm audit）。

---

## 6. 验收命令

```powershell
. .\scripts\env.ps1
cd frontend
npm install --no-audit --no-fund
npm run lint
npm run test
npm run typecheck
npm run build
cd ..
go build ./... ; go vet ./... ; go test ./... -count=1
powershell -ExecutionPolicy Bypass -File scripts\verify.ps1   # 期望 17 通过 / 4 跳过 / VERIFY OK
```

**新增克隆验证（必须做）**：把仓库 `git clone` 到临时目录（或用 `git worktree`），执行
`npm install && npm run typecheck`，确认**没有** `frontend/wailsjs` 也能通过（因为已入库）。

---

## 7. 风险与已知限制

1. **生成物入库带来 diff 噪声**：每次 Go 绑定/DTO 变更都会带 `wailsjs` 变更，属预期；靠同步校验兜底，禁止手改。
2. **npm devDependencies 体积**：eslint/vitest/jsdom 只进开发依赖，不进安装包（§2.5 包体预算不受影响）。
3. **jsdom 与 WebView2 差异**：不测 CSS/布局/真实事件循环；交互冒烟仍靠 `smoke.ps1` 与手工验收。
4. **测试 mock 边界**：mock 的是 `api/*` 适配层，不是 Wails 生成物；生成物签名变化由 typecheck 捕获。
5. **Node 版本**：本机 Node 24 / npm 11；ESLint 9 与 Vitest 3 要求 Node ≥ 20，CI 需固定 20+。
6. **覆盖率不上阈值**：先建立习惯，P2-4 或后续再定阈值；避免为过阈值写无意义测试（§8.4-28 精神）。

---

## 8. 提交拆分（建议 4 个）

```
docs(agents): wailsjs 生成物入库与前端质量门禁口径
chore(frontend): 接入 eslint 9 + vitest 3（配置与依赖）
test(frontend): CitationCard/Composer/sessions/chat 单测
chore(scripts): verify 接入 eslint/vitest 并校验 wailsjs 同步
```

---

## 9. 自检清单（提交前逐条打勾）

- [ ] `frontend/wailsjs` 已入库，`git clone` 后 typecheck 通过
- [ ] `npm run lint` 0 error / 0 warning；`any` 规则为 error
- [ ] `npm run test` 全过，且**没有** `globals: true`
- [ ] 幽灵消息回归用例确实会失败（临时回退修复逻辑验证一次，再恢复）
- [ ] 测试不依赖 Wails 运行时 / 不依赖 `wailsjs` 内部实现
- [ ] `verify.ps1` 汇总 17/4/0 且末尾 `VERIFY OK`
- [ ] 未顺手格式化无关文件；`App.vue` 等改动仅为修 lint
- [ ] 用户可见文案仍只在 `locales/zh-CN.ts`
