import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { VitePWA } from 'vite-plugin-pwa'
import AutoImport from 'unplugin-auto-import/vite'
import Components from 'unplugin-vue-components/vite'
import { ElementPlusResolver } from 'unplugin-vue-components/resolvers'
import { compression } from 'vite-plugin-compression2'
import { fileURLToPath, URL } from 'node:url'
import { readFileSync } from 'node:fs'

const APP_VERSION = (
  JSON.parse(
    readFileSync(new URL('./package.json', import.meta.url), 'utf8'),
  ) as { version: string }
).version

// unplugin-vue-components 的样式 import 在 transform 阶段才注入, Vite 启动扫描看不到.
// 不预构建时, 首次进入用到新组件的路由会触发 "optimized dependencies changed. reloading",
// 正在加载的旧 chunk 随即 404 (error loading dynamically imported module).
// 新增 Element Plus 组件时需同步补充此列表.
const ELEMENT_PLUS_COMPONENTS = [
  'alert', 'aside', 'avatar', 'badge', 'breadcrumb', 'breadcrumb-item',
  'button', 'card', 'checkbox', 'checkbox-group', 'col', 'collapse',
  'collapse-item', 'container', 'date-picker', 'descriptions',
  'descriptions-item', 'dialog', 'divider', 'drawer', 'dropdown',
  'dropdown-item', 'dropdown-menu', 'empty', 'form', 'form-item', 'header',
  'icon', 'input', 'input-number', 'link', 'loading', 'main', 'menu',
  'menu-item', 'option', 'page-header', 'pagination', 'progress', 'radio',
  'radio-button', 'radio-group', 'rate', 'result', 'row', 'scrollbar',
  'select', 'slider', 'space', 'step', 'steps', 'switch', 'tab-pane',
  'table', 'table-column', 'tabs', 'tag', 'time-select', 'timeline',
  'timeline-item', 'tooltip', 'tour', 'tour-step', 'upload',
]

export default defineConfig(({ command }) => ({
  // M-FE-22 修复：esbuild 顶层配置，仅 build 时 drop console/debugger，避免影响 dev 调试
  esbuild: {
    drop: command === 'build' ? ['console', 'debugger'] : undefined,
  },
  plugins: [
    vue(),
    VitePWA({
      registerType: 'autoUpdate',
      injectRegister: 'auto',
      manifest: {
        name: '抑郁症动态预警与干预系统',
        short_name: '抑郁预警系统',
        description: '基于多模态数据的智能风险评估平台',
        theme_color: '#2e6fa8',
        background_color: '#ffffff',
        display: 'standalone',
        scope: '/',
        start_url: '/',
        icons: [
          {
            src: '/icon-192x192.png',
            sizes: '192x192',
            type: 'image/png',
          },
          {
            src: '/icon-512x512.png',
            sizes: '512x512',
            type: 'image/png',
          },
        ],
      },
      workbox: {
        globPatterns: ['**/*.{js,css,html,ico,png,svg,woff2}'],
        globDirectory: 'dist',
        runtimeCaching: [
          {
            // SEC-FIX: 移除原 /api/ 运行时缓存（NetworkFirst 24h）。
            // API 响应包含风险评估、预警、日记等敏感健康数据，落盘到 Cache Storage
            // 可被任意 XSS / 共享浏览器配置读取，违反 PII 最小化原则。
            // API 请求保持默认网络直连，由 navigateFallbackDenylist 保证 SW 不拦截导航。
            urlPattern: /^https?:\/\/[^/]+\/api\/.*$/,
            handler: 'NetworkOnly',
            options: {},
          },
          {
            urlPattern: /\.(?:png|jpg|jpeg|svg|gif)$/,
            handler: 'StaleWhileRevalidate',
            options: {
              cacheName: 'image-cache',
              expiration: {
                maxEntries: 50,
                maxAgeSeconds: 60 * 60 * 24 * 7,
              },
            },
          },
          {
            urlPattern: /\.(?:woff2|woff|ttf)$/,
            handler: 'CacheFirst',
            options: {
              cacheName: 'font-cache',
              expiration: {
                maxEntries: 20,
                maxAgeSeconds: 60 * 60 * 24 * 365,
              },
            },
          },
        ],
        navigateFallback: '/offline.html',
        navigateFallbackDenylist: [/^\/api\//, /^\/ws\//],
        skipWaiting: true,
        clientsClaim: true,
        cleanupOutdatedCaches: true,
      },
      devOptions: {
        enabled: false,
      },
    }),
    AutoImport({
      imports: ['vue', 'vue-router', 'pinia'],
      resolvers: [ElementPlusResolver()],
      dts: 'src/auto-imports.d.ts',
    }),
    Components({
      resolvers: [ElementPlusResolver()],
      dts: 'src/components.d.ts',
    }),
    // PERF-P2-008 / L3: gzip 预压缩 (生产环境)
    // nginx 已移除 brotli 模块并启用 gzip_static，预生成 .gz 由 nginx 直接下发，
    // 避免构建出无法被服务的 .br 死产物并省去运行时压缩 CPU。
    command === 'build' && compression({
      algorithms: ['gzip'],
      exclude: [/\.png$/, /\.jpg$/, /\.jpeg$/, /\.gif$/, /\.webp$/, /\.ico$/, /\.woff2$/],
      threshold: 1024, // 仅压缩 >1KB 的文件
    }),
  ],
  define: {
    __CSP_NONCE__: JSON.stringify(process.env.VITE_CSP_NONCE || ''),
    // L2 版本 SSOT：前端展示版本直接取 package.json，与后端 app_version 由脚本校验一致。
    __APP_VERSION__: JSON.stringify(APP_VERSION),
  },
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
      // L-FE-1 修复：为跨项目共享的 common 目录提供别名，替代脆弱的 ../../../ 相对路径
      '@common': fileURLToPath(new URL('../common', import.meta.url))
    }
  },
  build: {
    // PERF-P2-008 / L3: gzip 预压缩已在 plugins 中通过 vite-plugin-compression2 启用
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes('node_modules')) return undefined
          // H-20 修复：调整匹配顺序，把更具体的匹配放在前面，避免被宽泛匹配误捕获
          // 使用路径分隔符匹配，避免 'vue' 误匹配 'vue-i18n'、'vue-router' 等

          // Icons (必须先于 element-plus 匹配，因为 @element-plus/icons-vue 包含 element-plus)
          if (id.includes('@element-plus/icons-vue')) return 'icons'
          // Router & state management (必须先于 vue 匹配，因为 vue-router 包含 vue)
          if (id.includes('vue-router')) return 'router'
          if (id.includes('vue-i18n')) return 'i18n'
          if (id.includes('pinia')) return 'state'
          // Core vue framework (精确匹配，避免匹配 vue-router/vue-i18n)
          // 包含 @vue/* 运行时包 (runtime-dom/reactivity/shared 等)
          if (/[\\/]node_modules[\\/](@vue|vue)[\\/]/.test(id)) return 'vue-core'
          // element-plus 分组拆分，减少主 chunk 体积（R-008 修复）
          //
          // Circular dependency 修复 (2026-07-15)：
          // 原实现额外拆分了 ep-form-advanced 和 ep-utility 两个子 chunk 以降低 TBT，
          // 但 element-plus 核心组件通过 hooks/utils 反向引用这两个 chunk 中的模块，
          // 形成 3 条循环依赖 (ep-utility↔element-plus / element-plus↔ep-form-advanced /
          // ep-utility→element-plus→ep-form-advanced→ep-utility)。
          // production 压缩后变量名跨 chunk 提前访问触发 TDZ
          // (ReferenceError: Cannot access 'X' before initialization)。
          // 修复：移除 ep-form-advanced / ep-utility 拆分，让这些组件回归 element-plus 主 chunk。
          // 保留 ep-table / ep-overlay / ep-display 拆分（单向依赖，无循环风险）。
          if (id.includes('element-plus')) {
            // 表格类重组件（Table/TableColumn/Pagination），仅列表页需要
            if (/[\\/]components[\\/](table|pagination)[\\/]/.test(id)) return 'ep-table'
            // 弹层类重组件（Dialog/Drawer），仅交互时需要
            if (/[\\/]components[\\/](dialog|drawer)[\\/]/.test(id)) return 'ep-overlay'
            // 展示类重组件（Descriptions/Steps/Timeline/Tabs），仅详情页需要
            if (/[\\/]components[\\/](descriptions|steps|timeline|tabs)[\\/]/.test(id)) return 'ep-display'
            // 其余所有 element-plus 模块（含 form-advanced / utility 类组件及核心 hooks/utils）
            // 统一归入主 chunk，避免与核心模块形成循环引用
            return 'element-plus'
          }
          // Charts - R-007 优化：移除未使用的 RadarChart/RadarComponent 后体积降至 462.80 KB
          // 仅匹配 echarts 路径，zrender 作为 echarts 依赖随 charts 懒加载。
          // ISS-03 修复：显式将 zrender 归入 charts chunk（而非落入默认 vendor 入口 chunk）。
          // 原实现把 zrender 留在 vendor，导致图表渲染器(~50KB gz)被首屏(登录页)白加载、
          // 且被 Lighthouse 标记为 unused-javascript。zrender 仅图表页使用，归入懒加载的
          // charts chunk 后：首屏 vendor 体积下降、charts chunk 从 462.80KB 涨到 ~631KB
          // （但 charts 本就路由懒加载，对首屏无影响）。首屏性能优先于单 chunk 体积。
          if (id.includes('echarts') || id.includes('zrender')) return 'charts'
          // Utilities
          if (id.includes('dompurify')) return 'security'
          if (id.includes('axios')) return 'http'
          // Default vendor chunk
          return 'vendor'
        },
        // Optimize chunk loading
        entryFileNames: 'assets/[name]-[hash].js',
        chunkFileNames: 'assets/[name]-[hash].js',
        assetFileNames: (assetInfo) => {
          const info = assetInfo.name || ''
          if (info.endsWith('.css')) return 'assets/[name]-[hash][extname]'
          if (info.endsWith('.png') || info.endsWith('.jpg') || info.endsWith('.jpeg') || info.endsWith('.gif') || info.endsWith('.svg')) {
            return 'assets/images/[name]-[hash][extname]'
          }
          return 'assets/[name]-[hash][extname]'
        },
      }
    },
    chunkSizeWarningLimit: 500,
    sourcemap: false,
    // M-FE-22 修复：改用 esbuild 压缩（比 terser 快 20-40 倍），
    // drop console/debugger 配置已移至顶层 esbuild 选项（仅 build 时生效）
    minify: 'esbuild',
    // 性能优化：CSS 代码分割
    cssCodeSplit: true,
    // 性能优化：预加载关键资源
    reportCompressedSize: false,
    // 性能优化：预渲染关键路由
    dynamicImportVarsOptions: {
      warnOnError: true,
      exclude: [/node_modules/],
    },
  },
  // 性能优化：模块预加载
  optimizeDeps: {
    include: [
      'vue',
      'vue-router',
      'pinia',
      '@element-plus/icons-vue',
      'axios',
      'echarts/core',
      'echarts/charts',
      'echarts/components',
      'echarts/renderers',
      ...ELEMENT_PLUS_COMPONENTS.map(
        (name) => `element-plus/es/components/${name}/style/css`,
      ),
    ],
    exclude: [],
  },
  test: {
    environment: 'jsdom',
    deps: {
      optimizer: {
        web: {
          include: ['vue', 'vue-router', 'pinia', 'element-plus', '@element-plus/icons-vue'],
        },
      },
    },
  },
  server: {
    host: '0.0.0.0',
    port: 5173,
    proxy: {
      // 根路径探针, 生产由 nginx 代理; 开发环境必须显式转发,
      // 否则落到 SPA fallback 返回 index.html, 管理端会误判所有服务异常.
      '/health': {
        target: process.env.VITE_BACKEND_PROXY_TARGET || 'http://localhost:8000',
        changeOrigin: true
      },
      '/api': {
        // L-修复：后端实际监听 8000 端口（见 Dockerfile/CI 脚本），修正代理目标端口
        target: process.env.VITE_BACKEND_PROXY_TARGET || 'http://localhost:8000',
        changeOrigin: true
      },
      // E1 修复：/uploads 为后端的鉴权路由（非 /api 前缀），开发态也需代理，
      // 否则图片/音频请求会被 Vite 的 SPA 回退返回 index.html。
      '/uploads': {
        target: process.env.VITE_BACKEND_PROXY_TARGET || 'http://localhost:8000',
        changeOrigin: true
      },
      '/ws': {
        target: process.env.VITE_BACKEND_PROXY_TARGET || 'http://localhost:8000',
        ws: true
      }
    }
  }
}))
