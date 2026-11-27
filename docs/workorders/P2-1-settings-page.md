# 工作单 P2-1 · 设置页与会话列表

| 项 | 值 |
| --- | --- |
| 任务编号 | P2-1 |
| 来源 | `docs/backlog.md` → `### P2-1 设置页与会话列表` |
| 优先级 | **最高**（做完之前，用户无法在界面里配置 LLM，产品等于只能本地摘要） |
| 预估改动 | 前端 8 文件（2 新建 6 修改）+ Go 2 文件（附带修复） |
| 契约基线 | `AGENTS.md` §1.2 §4.4 §5.1 §8.2-10 §8.4-24 §9 §10 |
| 验收人 | lead（提交前必须附命令输出，§8.4-29） |

---

## 1. 背景（为什么现在做）

P1-4 已把密钥落到 Windows 凭据管理器，`SetAPIKey` / `HasAPIKey` / `TestLLM` 都是真实实现并通过真实凭据管理器测试。
但前端**没有任何设置入口**：

- `frontend/src` 全仓不存在 `SetAPIKey` / `HasAPIKey` / `TestLLM` 调用；
- 没有 `SettingsView.vue`；
- `api/binding.ts` 只封装了 13 个方法，密钥相关一个都没有。

后果：用户无处输入 Key → `llmConfig()` 返回 nil → P2 永远走 M0 本地摘要（`done.m0=true`），而 `E_LLM_UNAUTHORIZED` 的 hint「请打开设置填写 API Key」指向一个不存在的页面。

**本单完成后的验收故事**：用户点侧栏齿轮 → 填 Base URL / 模型 / Key → 「测试连接」看到延迟 → 保存 → 回到对话提问 → 答案由模型流式生成、带 `[1]` 角标、`m0` 徽标消失。

---

## 2. 范围（精确到文件）

### 2.1 新建

| 文件 | 职责 |
| --- | --- |
| `frontend/src/stores/settings.store.ts` | 加载 / 编辑 / 校验 / 保存 / 测试连接 / 脏标记 / 错误 |
| `frontend/src/views/SettingsView.vue` | 表单 UI（LLM 段 + RAG 段 + 底部操作条） |

### 2.2 修改

| 文件 | 改动 |
| --- | --- |
| `frontend/src/types/models.ts` | 追加 UI 侧 `Settings` / `LLMSettings` / `RAGSettings` / `TestResult`，**不直接引用 `wailsjs/go/models.ts` 里的 `config.*` 类** |
| `frontend/src/api/binding.ts` | 追加 `getSettings / saveSettings / setApiKey / hasApiKey / testLLM` 五个封装 |
| `frontend/src/stores/app.store.ts` | 增加 `view: 'chat' \| 'settings'` 与 `openSettings / closeSettings` |
| `frontend/src/App.vue` | 侧栏底部齿轮按钮；`<main>` 内按 `app.view` 切换 `ChatView` / `SettingsView` |
| `frontend/src/locales/zh-CN.ts` | 追加 §4.2 列出的全部文案键 |
| `frontend/src/styles/main.css` | 追加 `.dm-settings*` 样式（只用现有 `--dm-*` 变量） |
| `internal/binding/binding.go` | 附带修复 A / B（见 §5） |
| `internal/binding/binding_test.go` | 为 A / B 各补 1 条单测 |

### 2.3 明确不做

- 不引入 vue-router、UI 组件库、Tailwind（§2.1）；
- 不做会话列表（那是同一 backlog 条目的后半部分，**本单只做设置页**，会话列表另开单，避免 diff 过大）；
- 不改 `config.yaml` 结构、不改 `Settings` 的 Go 结构体；
- 不做 keyless 本地模型（Ollama 免 Key）——已在 `docs/backlog.md` 登记为 S-10；
- 不做 i18n 多语言（只有 `zh-CN.ts`）。

---

## 3. 数据契约（照抄，不许改名）

### 3.1 绑定方法（`frontend/wailsjs/go/binding/Binding.d.ts` 现有签名）

```ts
GetSettings(): Promise<binding.Settings>   // { llm, rag, ui, privacy, has_api_key }
SaveSettings(arg1: binding.Settings): Promise<void>
SetAPIKey(arg1: string /*provider*/, arg2: string /*key*/): Promise<void>   // key 传 "" = 删除
HasAPIKey(arg1: string /*provider*/): Promise<boolean>
TestLLM(arg1: string /*provider*/): Promise<binding.TestResult>            // { ok, latency_ms, message? }
```

> **修正 backlog 里的过时提醒**：`Settings` 的 JSON 已经是 snake_case（Go 结构体带 json tag，Wails 生成的是 `llm/rag/ui/privacy/has_api_key`）。**不需要**把 DTO 改成基础类型参数。
> 但 UI 仍应在 `types/models.ts` 定义自己的 interface，不要直接 `import { config }`，避免 `config.LLM` 这类生成类泄漏进组件。

### 3.2 设置形状

```ts
interface LLMSettings {
  provider: string          // "openai_compatible" | "ollama"，默认 openai_compatible
  base_url: string
  model: string
  temperature: number
  max_tokens: number
  timeout_seconds: number
}
interface RAGSettings {
  top_k: number
  min_score: number
  chunk_size: number
  chunk_overlap: number
  max_context_tokens: number
  enable_rerank: boolean    // 本单只读展示/不可编辑（后端未实现重排）
}
interface Settings {
  llm: LLMSettings
  rag: RAGSettings
  has_api_key: boolean
}
interface TestResult { ok: boolean; latency_ms: number; message?: string }
```

### 3.3 字段校验规则（前端保存前必须拦住）

| 字段 | 规则 | 违规文案键 |
| --- | --- | --- |
| `base_url` | 非空，`http://` 或 `https://` 开头，不以 `/` 结尾（保存前 `trimEnd('/')`） | `invalidBaseUrl` |
| `model` | 非空 | `invalidModel` |
| `temperature` | 0 ≤ x ≤ 2 | `invalidRange` |
| `max_tokens` | 1 ≤ x ≤ 32768 | `invalidRange` |
| `timeout_seconds` | 1 ≤ x ≤ 600 | `invalidRange` |
| `top_k` | 1 ≤ x ≤ 100 | `invalidRange` |
| `min_score` | 0 ≤ x ≤ 1 | `invalidRange` |
| `chunk_size` | 64 ≤ x ≤ 4096 | `invalidRange` |
| `chunk_overlap` | 0 ≤ x < chunk_size | `invalidOverlap` |
| `max_context_tokens` | 256 ≤ x ≤ 32000 | `invalidRange` |

校验失败时「保存」按钮 disabled + 对应字段下方显示红字，**不要**用 toast 一把梭。

---

## 4. UI 规格

### 4.1 结构

```
App.vue
├── aside.dm-sidebar
│     └── 底部新增按钮 `.dm-btn--icon`（gear 图标用内联 SVG，不引图标库）→ app.openSettings()
└── main.dm-main
      ├── ChatView        （app.view === 'chat'）
      └── SettingsView    （app.view === 'settings'）
```

`SettingsView` 自上而下：

1. 标题行：`设置` + 右侧「返回对话」按钮（`app.closeSettings()`）；
2. `LLM 接入` 卡片：
   - provider 下拉（`openai_compatible` / `ollama`）；
   - Base URL 输入（placeholder 用默认值 `https://api.deepseek.com/v1`）；
   - 模型输入；
   - Key：`type="password"` + 「已配置 / 未配置」徽标 + 「清除」按钮；
     输入框**永不回填**真实 Key（后端也不返回，§8.2-10）；placeholder 在已配置时为「已保存，留空表示不修改」；
   - temperature / max_tokens / timeout_seconds（number input，`step` 0.1 / 1 / 1）；
   - 「测试连接」按钮 → 调 `testLLM(provider)`，成功显示 `连接成功 · {{latency_ms}}ms`，失败显示 `code + message + hint`；
3. `检索参数` 卡片：top_k / min_score / chunk_size / chunk_overlap / max_context_tokens；`enable_rerank` 只读展示「暂不支持」；
4. 底部 sticky 操作条：`保存`（主按钮，有未保存改动才 enabled）+ `重置`（丢弃改动重读 `getSettings`）。

### 4.2 文案键（全部加进 `locales/zh-CN.ts`，组件里禁止硬编码中文）

```
settings: '设置'
settingsHint: '配置大模型接入与检索参数；密钥只保存在 Windows 凭据管理器'
backToChat: '返回对话'
llmSection: '大模型接入'
provider: '供应商'
baseUrl: '接口地址'
baseUrlPlaceholder: 'https://api.deepseek.com/v1'
model: '模型'
apiKey: 'API Key'
apiKeyConfigured: '已配置'
apiKeyMissing: '未配置'
apiKeyPlaceholder: '粘贴 API Key（不会写入配置文件）'
apiKeyKeepPlaceholder: '已保存，留空表示不修改'
clearKey: '清除'
clearKeyConfirm: '确定要删除已保存的 API Key 吗？'
temperature: '温度'
maxTokens: '最大输出 tokens'
timeoutSeconds: '超时（秒）'
testConnection: '测试连接'
testing: '测试中…'
testOk: (ms: number) => `连接成功 · ${ms}ms`
ragSection: '检索参数'
topK: '召回条数 top_k'
minScore: '相似度下限 min_score'
chunkSize: '切块大小 chunk_size'
chunkOverlap: '切块重叠 chunk_overlap'
maxContextTokens: '上下文预算 max_context_tokens'
rerankUnsupported: '重排暂不支持，固定关闭'
save: '保存'
saving: '保存中…'
saved: '已保存'
reset: '重置'
unsaved: '有未保存的改动'
invalidBaseUrl: '地址必须以 http:// 或 https:// 开头'
invalidModel: '模型名不能为空'
invalidRange: (min: number, max: number) => `取值范围 ${min}–${max}`
invalidOverlap: '重叠必须小于切块大小'
keyringUnavailable: '凭据管理器不可用，请检查系统策略'
```

### 4.3 交互规则（必须逐条实现）

1. **进入设置页**时 `getSettings()`；失败用 `toAppError` 展示 code + hint（§5.1）。
2. **Key 输入框**只保存到组件内的 `ref`，**不进 Pinia、不进 localStorage、不进日志**；保存成功后清空输入框并把 `has_api_key` 置 true。
3. **保存顺序**：先 `setApiKey(provider, keyInput)`（若用户填了 Key），再 `saveSettings(settings)`；任一步失败都停在设置页并展示错误，**不要**部分保存后跳回。
4. **Key 留空** = 不修改；点「清除」= `setApiKey(provider, '')`，需 `confirm()` 二次确认（用 `clearKeyConfirm` 文案）。
5. **测试连接**用「当前表单值」而不是已保存值吗？→ **不**。本单要求：测试连接使用已保存配置（提示用户「修改后请先保存再测试」），避免出现「测试通过但实际提问用旧配置」的错位。
6. **保存成功后**不需要重启引擎（config 是指针共享，`Ask` 立即生效）；但 UI 要提示「已保存」2 秒后消失。
7. **切换视图**不销毁 `ChatView` 的输入内容（用 `v-show` 而非 `v-if`，或把草稿提到 store）。
8. 任何情况下 `E_LLM_UNAUTHORIZED` 都要显示 hint 并高亮 Key 输入框。

---

## 5. 附带修复（同一提交内，Go 侧）

### A. 区分「凭据读取失败」与「未配置」

现状：`llmAPIKey()` 把所有 `GetKey` 错误都当空字符串，`TestLLM` 也把非 `ErrKeyNotFound` 的错误走到「尚未配置 API Key」，用户会被误导去重填 Key。

要求：

- `TestLLM` 中：`errors.Is(err, security.ErrKeyNotFound)` → `E_LLM_UNAUTHORIZED`（"尚未配置 API Key"）；**其他错误** → `E_INTERNAL`，message「读取凭据管理器失败」，hint「凭据管理器可能被组策略禁用」。
- `GetSettings` 的 `has_api_key` 维持现状（失败按 false），但 `Warn` 日志保留。
- 单测：用注入的 error keyring（`MemoryKeyring` 加一个 `failGet bool`，或新建一个返回固定错误的 `brokenKeyring` 测试类型）断言 `TestLLM` 返回 `E_INTERNAL` 而不是 `E_LLM_UNAUTHORIZED`。

### B. `TestLLM` 对不支持 `/models` 的端点不要误报

现状：`GET {base_url}/models` 返回 404/405 时落到 `default` 分支 → `E_LLM_UPSTREAM`「LLM 返回 HTTP 404」，用户会以为 Key 或地址填错。

要求：

- 收到 **404/405/501** 时，改为 `POST {base_url}/chat/completions`，body `{"model": "<cfg.Model>", "messages":[{"role":"user","content":"ping"}], "max_tokens": 1, "stream": false}`，带同样的 `Authorization`；
  - 2xx → `TestResult{OK:true, latency_ms}`，`message: "连接成功（该端点不支持 /models）"`；
  - 401/403 → `E_LLM_UNAUTHORIZED`；429 → `E_LLM_RATE_LIMIT`；其他 → `E_LLM_UPSTREAM`。
- 单测：httptest 对 `/models` 返回 404、对 `/chat/completions` 返回 200，断言 `OK=true` 且 message 含「不支持 /models」。
- 失败兜底：若 POST 也 404，返回 `E_LLM_UPSTREAM`，message 明确「该地址不是 OpenAI 兼容端点」，hint 提示检查 Base URL 是否包含 `/v1`。

---

## 6. 验收标准（缺一不可）

### 6.1 命令（贴输出摘要到交付说明）

```powershell
# 在仓库根目录执行；先让缓存/临时目录落在仓库内（见 scripts/env.ps1）
. .\scripts\env.ps1

npm --prefix frontend run typecheck     # 0 error
npm --prefix frontend run build         # dist 生成
go build ./... ; go vet ./...           # 均 0

# 若安装包步骤剪掉了 dev extra（uv sync 不收未声明的 extra）：
Push-Location sidecar; uv sync --extra dev --frozen; Pop-Location

go test ./internal/binding -count=1 -v  # 全 PASS，含新增 A/B 两条
powershell -ExecutionPolicy Bypass -File scripts\verify.ps1   # VERIFY OK 14/6/0
```

### 6.2 结构断言（必须用命令证明，不许口头声称）

```powershell
# 1) 组件禁止直连 window.go.*（过滤注释行，否则 api/binding.ts 的头注释会误报）
Get-ChildItem frontend\src -Recurse -Include *.vue,*.ts |
  Select-String 'window\.go' |
  Where-Object { $_.Line -notmatch '^\s*(//|\*|<!--)' }        # 期望 0 命中

# 2) 组件禁止硬编码中文（注释同样要排除）
Get-ChildItem frontend\src\views,frontend\src\components -Recurse -Include *.vue |
  Select-String '[\u4e00-\u9fa5]' |
  Where-Object { $_.Line -notmatch '^\s*(//|\*|<!--)' }        # 期望 0 命中

# 3) Key 不得进 localStorage / Pinia（注释会提到这几个词，需过滤）
Get-ChildItem frontend\src -Recurse -Include *.ts,*.vue |
  Select-String 'localStorage|sessionStorage' |
  Where-Object { $_.Line -notmatch '^\s*(//|\*|<!--)' }        # 期望 0 命中

# 4) 新方法已进 api 层
Select-String -Path frontend\src\api\binding.ts -Pattern 'getSettings|saveSettings|setApiKey|hasApiKey|testLLM'  # ≥4 条命中
```

> PowerShell 5.1 的 `Select-String` **没有 `-Recurse` 参数**，必须用 `Get-ChildItem -Recurse | Select-String`，
> 且注释行要单独过滤（本机实测，2026-11-27）。

### 6.3 GUI 手测（无真人可代劳时，至少完成 1、2、5 项并说明）

1. `wails build` 后启动 `build\bin\DocMind.exe`，侧栏出现齿轮，点击进入设置页；
2. 表单回填 `config.yaml` 当前值，`has_api_key` 徽标与实际凭据一致；
3. 启动 stub：
   ```powershell
   cd sidecar; uv run python ..\scripts\llm-stub.py --port 8800
   ```
   设置页填 `http://127.0.0.1:8800/v1` / `stub-model` / Key 随便填 → 保存 → 测试连接显示 `连接成功 · xx ms`；
4. 回对话提问「违约金比例是多少？」→ 回答含 `[1]`、引用卡片可定位、**不出现 M0 徽标**；
5. 清除 Key → 提问 → 出现 `E_LLM_UNAUTHORIZED` 且 hint 指向设置页；`%LOCALAPPDATA%\DocMind\config\config.yaml` 里 `Select-String 'sk-'` 无命中；
6. 关闭再打开应用，`has_api_key` 仍为已配置（凭据管理器持久化生效）。

### 6.4 不许出现的回归

- `smoke.ps1` 仍全绿（引擎契约不受影响）；
- `frontend/wailsjs/**` 不得手改（生成物，§8.4-23）；
- 包体仍 ≤ 180MB（本单不加依赖，应无变化）。

---

## 7. 提交方式

建议两个提交，**不要一坨**：

1. `feat(frontend): 设置页与 LLM 接入配置`（前端 6 文件 + locale + 样式）
2. `fix(app): TestLLM 区分凭据故障并兼容无 /models 端点`（Go 2 文件 + 测试）

提交信息写中文摘要，body 说明「为什么」与「验证方式」。

---

## 8. 已知限制（本单不修，写进 backlog）

- **S-10**：provider=`ollama` 时无需 API Key，但 `llmConfig()` 目前以「有 Key」为启用条件 → 本地模型仍走 M0。修复需要同时改 `llmConfig` 判定、`TestLLM` 无 Key 分支与 UI 徽标语义，另开单（已登记在 backlog S 表）。
- 会话列表不在本单范围（P2-1 后半部分）。
- `enable_rerank` 后端未实现，UI 只读。

---

## 9. 交付说明模板（四段，§10-6）

```
改了什么：<文件级清单>
为什么：<对应本单哪条验收>
怎么验证：<命令 + 输出摘要 + 手测第几项通过/未做>
未做与风险：<S-10 / 未手测的项 / 需要人确认的点>
```

---

## 10. 自检清单（提交前逐条打勾，写进交付说明）

- [ ] 端口/字段名/错误码与 §3 一致，无自造字段
- [ ] 中文文案全部在 `locales/zh-CN.ts`，组件零硬编码
- [ ] Key 只在组件 ref 与凭据管理器里出现，未进 Pinia/localStorage/日志
- [ ] 保存/清除/测试三条路径都有失败处理（code + hint）
- [ ] `window.go.*` 零直连，全部经 `api/binding.ts`
- [ ] 未新增任何依赖，`package.json` 无变化
- [ ] `typecheck` / `build` / `go test` / `verify.ps1` 全绿并贴输出
- [ ] 未手改 `frontend/wailsjs/**`
- [ ] `wails build` 后包体仍在 180MB 内
