import js from '@eslint/js'
import pluginVue from 'eslint-plugin-vue'
import { defineConfigWithVueTs, vueTsConfigs } from '@vue/eslint-config-typescript'
import globals from 'globals'

// ESLint 9 flat config（W2-5，2026-12-03）：自 .eslintrc.cjs（eslint 8 legacy 体系）等价迁移。
// 规则集逐条对齐：eslint:recommended + @vue/typescript/recommended + plugin:vue/vue3-recommended
// → js.configs.recommended + vueTsConfigs.recommended + pluginVue.configs['flat/recommended']。
// 自定义规则、测试豁免、ignorePatterns 全部原样保留；CI 棘轮 --max-warnings 144 口径不变。
export default defineConfigWithVueTs(
  {
    name: 'app/files-to-lint',
    // 与旧 lint 命令 --ext .vue,.ts,.tsx,.js,.jsx 的扫描面对齐（不含 .mjs/.cjs）
    files: ['**/*.{js,jsx,ts,tsx,vue}'],
  },
  {
    name: 'app/files-to-ignore',
    // 构建产物与报告目录（旧 .eslintrc.cjs ignorePatterns 的 dist/node_modules/coverage 之外，
    // 补上实际存在的 dist-http、playwright 产物与 lighthouse 报告，与旧扫描面对齐）
    ignores: [
      'dist/**',
      'dist-http/**',
      'coverage/**',
      'playwright-report/**',
      'test-results/**',
      '**/*.d.ts',
      // flat config 默认扫描 .mjs/.cjs；旧 --ext 面不含它们，等价排除
      '**/*.mjs',
      '**/*.cjs',
    ],
  },
  js.configs.recommended,
  pluginVue.configs['flat/recommended'],
  vueTsConfigs.recommended,
  {
    name: 'app/custom-rules',
    // eslint 8 默认不报告失效的 eslint-disable 指令，eslint 9 默认改为 warn；
    // 为保持棘轮口径不变，回置到 eslint 8 语义
    linterOptions: {
      reportUnusedDisableDirectives: 'off',
    },
    languageOptions: {
      ecmaVersion: 2021,
      globals: {
        ...globals.browser,
        ...globals.node,
      },
    },
    rules: {
      // 错误级别 - 可运行优先
      'no-console': process.env.NODE_ENV === 'production' ? 'warn' : 'off',
      'no-debugger': process.env.NODE_ENV === 'production' ? 'warn' : 'off',

      // Vue 规则（vue/no-multiple-template-root 是 vue2-only 规则，flat/recommended 不含，不再显式关闭）
      'vue/multi-word-component-names': 'off',

      // TypeScript 规则 - 首轮适度放宽
      '@typescript-eslint/no-explicit-any': 'warn',
      // tseslint 8 recommended 新增此规则（v7 无）；旧体系 0 errors 基线不含它，
      // 按规则集等价迁移原则关闭（expect() 断言链等表达式语句是测试惯用法）
      '@typescript-eslint/no-unused-expressions': 'off',
      '@typescript-eslint/no-unused-vars': [
        'error',
        {
          argsIgnorePattern: '^_',
          varsIgnorePattern: '^_',
          ignoreRestSiblings: true,
          // tseslint 8 默认 caughtErrors: 'all'（v7 默认 'none'），回置 v7 语义
          caughtErrors: 'none',
        },
      ],

      // 风格规则 - 由 Prettier 处理，ESLint 不重复
      quotes: 'off',
      semi: 'off',
      indent: 'off',
    },
  },
  {
    name: 'app/test-overrides',
    // 测试文件允许使用 any (mock 对象、类型绕过是测试中的常见模式)
    files: ['**/*.test.ts', '**/*.test.tsx', '**/*.spec.ts', '**/*.spec.tsx'],
    rules: {
      '@typescript-eslint/no-explicit-any': 'off',
    },
  },
)
