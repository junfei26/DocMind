// ESLint 9 flat config（工作单 P2-3 §3.1）。口径：0 error / 0 warning。
import js from '@eslint/js'
import pluginVue from 'eslint-plugin-vue'
import tseslint from 'typescript-eslint'
import globals from 'globals'

export default tseslint.config(
  // 生成物与产物不做 lint（wailsjs 禁止手改，lint 无意义）
  { ignores: ['dist/**', 'coverage/**', 'wailsjs/**', 'node_modules/**', 'src/types/generated.ts'] },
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
      'vue/multi-word-component-names': 'off', // App.vue 是既有命名
      'vue/max-attributes-per-line': 'off', // 与现有模板风格冲突，不引入格式化噪声
      'vue/html-self-closing': 'off', // 同上：textarea 等现有写法保留
      // 以下三条同为纯格式规则，--fix 会重排全部模板（44 处）；与 max-attributes-per-line
      // 同一取舍：保留现有紧凑风格，格式化不在本单范围（P2-3 工作单 §2.2）
      'vue/singleline-html-element-content-newline': 'off',
      'vue/first-attribute-linebreak': 'off',
      'vue/html-closing-bracket-newline': 'off'
    }
  },
  {
    // 本配置文件自身跑在 Node 环境，不套 browser globals
    files: ['eslint.config.js', 'vitest.config.ts'],
    languageOptions: { globals: { ...globals.node } }
  }
)
