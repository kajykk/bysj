<template>
  <el-breadcrumb
    :separator-icon="ArrowRight"
    class="breadcrumb-nav"
    :aria-label="t('layout.breadcrumbAria')"
  >
    <el-breadcrumb-item
      v-for="(item, index) in breadcrumbs"
      :key="index"
      :to="item.path"
    >
      {{ item.title }}
    </el-breadcrumb-item>
  </el-breadcrumb>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ArrowRight } from '@element-plus/icons-vue'

const route = useRoute()
const { t, te } = useI18n()

interface BreadcrumbItem {
  path: string
  title: string
}

/**
 * R14 修复：路由 meta.title 存的是 i18n key（如 `nav.admin.opsDashboard`），
 * 原实现直接渲染 key 本身，页面顶部实际显示 "nav.admin.opsDashboard"。
 * 这里统一翻译；仅当 key 不存在时回退原字符串（兼容非 i18n 的 meta.title）。
 */
const translateTitle = (title: string): string => (te(title) ? t(title) : title)

const breadcrumbs = computed<BreadcrumbItem[]>(() => {
  const items: BreadcrumbItem[] = []
  const matched = route.matched.filter(item => item.meta?.title)

  for (const record of matched) {
    if (record.meta.title) {
      items.push({
        path: record.path,
        title: translateTitle(record.meta.title as string),
      })
    }
  }

  return items
})
</script>

<style scoped>
.breadcrumb-nav {
  line-height: 60px;
}
</style>
