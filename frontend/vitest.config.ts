import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'
import Components from 'unplugin-vue-components/vite'
import { ElementPlusResolver } from 'unplugin-vue-components/resolvers'
import { fileURLToPath, URL } from 'node:url'

export default defineConfig({
  plugins: [
    vue(),
    // 与 vite.config.ts 保持一致，使 Element Plus 组件在测试环境中可被自动解析
    // importStyle: false 避免在 jsdom 中加载 CSS 文件导致 "Unknown file extension .css" 错误
    Components({
      resolvers: [ElementPlusResolver({ importStyle: false })],
      dts: false,
    }),
  ],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
      '@common': fileURLToPath(new URL('../common', import.meta.url))
    }
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test-setup.ts'],
    include: ['src/**/*.test.ts', 'src/**/*.test.js'],
    testTimeout: 30000,
    coverage: {
      provider: 'v8',
      reporter: ['text', 'json', 'html', 'lcov'],
      reportsDirectory: 'coverage',
      // MAINT-P3-001: 覆盖率门禁。阈值 SSOT 见 docs/COVERAGE_ROADMAP.md。
      // 注：此前注释称“与 backend --cov-fail-under=50 一致”有误——后端全量门禁实为 40%
      //（见 .github/workflows/coverage.yml），前后端门禁相互独立，此处仅声明前端值。
      // 2026-11-29 对齐 SSOT 当前档 T2（配置此前停在 T0 50/50/40/50，落后文档两档）：
      // 本地实测 1546 passed 时 Stmts 66.81 / Branch 60.37 / Funcs 62.73 / Lines 69.42，
      // 四维均过 T2（60/60/50/60），最薄为 functions +2.73；T3（70/70/60/70）尚差 statements/branches。
      thresholds: {
        lines: 60,
        functions: 60,
        branches: 50,
        statements: 60
      }
    }
  }
})
