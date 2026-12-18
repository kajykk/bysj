<template>
  <div class="admin-accounts-page">
    <el-card shadow="never">
      <template #header>
        <div class="page-header">
          <div>
            <h2>{{ t('adminAccounts.title') }}</h2>
            <p>{{ t('adminAccounts.subtitle') }}</p>
          </div>
          <el-button
            type="primary"
            @click="createVisible = true"
          >
            {{ t('adminAccounts.create') }}
          </el-button>
        </div>
      </template>

      <el-form
        inline
        class="filters"
        @submit.prevent
      >
        <el-form-item :label="t('adminAccounts.keyword')">
          <el-input
            v-model="filters.keyword"
            clearable
            :placeholder="t('adminAccounts.keywordPlaceholder')"
            class="keyword-input"
            @keyup.enter="handleSearch"
          />
        </el-form-item>
        <el-form-item :label="t('adminAccounts.role')">
          <el-select
            v-model="filters.role"
            clearable
            class="filter-select"
          >
            <el-option
              :label="t('role.user')"
              value="user"
            />
            <el-option
              :label="t('role.counselor')"
              value="counselor"
            />
            <el-option
              v-if="isSuperAdmin"
              :label="t('role.admin')"
              value="admin"
            />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('adminAccounts.status')">
          <el-select
            v-model="filters.status"
            clearable
            class="filter-select"
          >
            <el-option
              :label="t('adminAccounts.active')"
              value="active"
            />
            <el-option
              :label="t('adminAccounts.inactive')"
              value="inactive"
            />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button
            type="primary"
            @click="handleSearch"
          >
            {{ t('common.search') }}
          </el-button>
          <el-button @click="handleResetFilters">
            {{ t('common.reset') }}
          </el-button>
        </el-form-item>
      </el-form>

      <el-alert
        v-if="loadError"
        :title="loadError"
        type="error"
        :closable="false"
        show-icon
        class="load-error"
      />

      <el-table
        v-loading="loading"
        :data="accounts"
        row-key="id"
        class="accounts-table"
      >
        <el-table-column
          prop="id"
          :label="t('adminAccounts.id')"
          width="76"
        />
        <el-table-column
          :label="t('adminAccounts.account')"
          min-width="170"
        >
          <template #default="{ row }">
            <div class="account-name">
              {{ row.nickname || row.username }}
            </div>
            <div class="account-username">
              @{{ row.username }}
            </div>
          </template>
        </el-table-column>
        <el-table-column
          prop="email"
          :label="t('adminAccounts.email')"
          min-width="190"
        />
        <el-table-column
          :label="t('adminAccounts.role')"
          width="110"
        >
          <template #default="{ row }">
            <el-tag :type="roleTagType(row.role)">
              {{ roleLabel(row.role) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          :label="t('adminAccounts.status')"
          width="100"
        >
          <template #default="{ row }">
            <el-tag :type="row.status === 'active' ? 'success' : 'info'">
              {{ row.status === 'active' ? t('adminAccounts.active') : t('adminAccounts.inactive') }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          :label="t('adminAccounts.security')"
          width="120"
        >
          <template #default="{ row }">
            <el-tag
              v-if="row.must_change_password"
              type="warning"
              size="small"
            >
              {{ t('adminAccounts.mustChange') }}
            </el-tag>
            <span v-else>—</span>
          </template>
        </el-table-column>
        <el-table-column
          :label="t('adminAccounts.lastLogin')"
          min-width="160"
        >
          <template #default="{ row }">
            {{ formatDate(row.last_login_at) }}
          </template>
        </el-table-column>
        <el-table-column
          :label="t('common.actions')"
          width="250"
          fixed="right"
        >
          <template #default="{ row }">
            <el-button
              link
              :type="row.status === 'active' ? 'danger' : 'success'"
              :disabled="isSelf(row)"
              :title="isSelf(row) ? t('adminAccounts.selfActionDisabled') : undefined"
              @click="confirmToggleStatus(row)"
            >
              {{ row.status === 'active' ? t('adminAccounts.disable') : t('adminAccounts.enable') }}
            </el-button>
            <el-dropdown
              trigger="click"
              :disabled="isSelf(row)"
              @command="(command: string) => handleRoleCommand(row, command)"
            >
              <el-button
                link
                type="primary"
                :disabled="isSelf(row)"
              >
                {{ t('adminAccounts.changeRole') }}
              </el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item
                    v-for="role in availableRoles(row)"
                    :key="role"
                    :command="role"
                    :disabled="role === row.role"
                  >
                    {{ roleLabel(role) }}
                  </el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
            <el-button
              link
              type="warning"
              :disabled="isSelf(row)"
              :title="isSelf(row) ? t('adminAccounts.selfPasswordDisabled') : undefined"
              @click="openReset(row)"
            >
              {{ t('adminAccounts.resetPassword') }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <el-pagination
        ref="pagerRef"
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[10, 20, 50, 100]"
        :layout="paginationLayout"
        class="pagination"
        @current-change="loadAccounts"
        @size-change="handleSizeChange"
      />
    </el-card>

    <AccountCreateDialog
      v-model="createVisible"
      :can-create-admin="isSuperAdmin"
      @created="handleCreated"
      @failed="showError"
    />
    <AccountResetPasswordDialog
      v-model="resetVisible"
      :account="resetTarget"
      @reset="handleResetSuccess"
      @failed="showError"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import { adminAccountsApi, type AccountRole, type AdminAccount } from '@/api/adminAccounts'
import { useAuthStore } from '@/stores/auth'
import { normalizeHttpErrorInfo } from '@/utils/httpError'
import AccountCreateDialog from './accounts/AccountCreateDialog.vue'
import AccountResetPasswordDialog from './accounts/AccountResetPasswordDialog.vue'
import { useBreakpoint } from '@/composables/useBreakpoint'
import { labelPageSizeSelect } from '@/utils/paginationA11y'

const { t, locale } = useI18n()
const auth = useAuthStore()
const { isMobile } = useBreakpoint()
const pagerRef = ref()
// R14：小屏去掉 total/sizes/jumper，避免分页在 375px 横向溢出
const paginationLayout = computed(() =>
  isMobile.value ? 'prev, pager, next' : 'total, sizes, prev, pager, next, jumper'
)
const applyPagerA11y = () => {
  nextTick(() => labelPageSizeSelect(pagerRef.value, t('common.pageSizeAria')))
}
watch(paginationLayout, applyPagerA11y)
const isSuperAdmin = computed(() => auth.role === 'super_admin')
const accounts = ref<AdminAccount[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)
const loadError = ref('')
const createVisible = ref(false)
const resetVisible = ref(false)
const resetTarget = ref<AdminAccount | null>(null)
const filters = reactive<{ keyword: string; role: AccountRole | ''; status: 'active' | 'inactive' | '' }>({
  keyword: '', role: '', status: '',
})

function isSelf(row: unknown) {
  return (row as AdminAccount).id === auth.user?.id
}

function roleLabel(role: string) {
  if (role === 'super_admin') return t('role.superAdmin')
  if (role === 'admin') return t('role.admin')
  if (role === 'counselor') return t('role.counselor')
  return t('role.user')
}

function roleTagType(role: string) {
  if (role === 'super_admin' || role === 'admin') return 'danger'
  if (role === 'counselor') return 'warning'
  return 'success'
}

function availableRoles(row: unknown): AccountRole[] {
  const account = row as AdminAccount
  const roles: AccountRole[] = ['user', 'counselor']
  if (isSuperAdmin.value && account.role !== 'super_admin') roles.push('admin')
  return roles
}

function formatDate(value: string | null) {
  // R06：从未登录的账号没有 last_login_at，明确显示“从未登录”而非占位符
  if (!value) return t('adminAccounts.neverLogin')
  const date = new Date(value.endsWith('Z') ? value : `${value}Z`)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(locale.value)
}

async function loadAccounts() {
  loading.value = true
  loadError.value = ''
  try {
    const data = await adminAccountsApi.list({
      page: page.value,
      page_size: pageSize.value,
      keyword: filters.keyword.trim() || undefined,
      role: filters.role || undefined,
      status: filters.status || undefined,
    })
    accounts.value = data.items
    total.value = data.total
  } catch (error) {
    loadError.value = normalizeHttpErrorInfo(error, t('adminAccounts.loadFailed')).detail
  } finally {
    loading.value = false
  }
}

function handleSearch() {
  page.value = 1
  void loadAccounts()
}

function handleResetFilters() {
  filters.keyword = ''
  filters.role = ''
  filters.status = ''
  page.value = 1
  void loadAccounts()
}

function handleSizeChange() {
  page.value = 1
  void loadAccounts()
}

async function confirmToggleStatus(row: unknown) {
  const account = row as AdminAccount
  if (isSelf(account)) return
  const nextStatus = account.status === 'active' ? 'inactive' : 'active'
  try {
    await ElMessageBox.confirm(
      t(nextStatus === 'inactive' ? 'adminAccounts.disableConfirm' : 'adminAccounts.enableConfirm', { name: account.username }),
      t('common.warning'),
      { type: 'warning', confirmButtonText: t('common.confirm'), cancelButtonText: t('common.cancel') }
    )
  } catch {
    return
  }
  try {
    await adminAccountsApi.updateStatus(account.id, nextStatus)
    ElMessage.success(t('common.updateSuccess'))
    await loadAccounts()
  } catch (error) {
    showError(normalizeHttpErrorInfo(error, t('common.updateFailed')).detail)
  }
}

async function handleRoleCommand(row: unknown, command: string) {
  const account = row as AdminAccount
  if (isSelf(account) || !['user', 'counselor', 'admin'].includes(command)) return
  const nextRole = command as AccountRole
  if (nextRole === account.role) return
  try {
    await ElMessageBox.confirm(
      t('adminAccounts.roleConfirm', { name: account.username, role: roleLabel(nextRole) }),
      t('adminAccounts.changeRole'),
      { type: 'warning', confirmButtonText: t('common.confirm'), cancelButtonText: t('common.cancel') }
    )
    await adminAccountsApi.updateRole(account.id, nextRole)
    ElMessage.success(t('common.updateSuccess'))
    await loadAccounts()
  } catch (error) {
    if (error === 'cancel' || error === 'close') return
    showError(normalizeHttpErrorInfo(error, t('common.updateFailed')).detail)
  }
}

function openReset(row: unknown) {
  const account = row as AdminAccount
  if (isSelf(account)) return
  resetTarget.value = account
  resetVisible.value = true
}

function showError(message: string) {
  ElMessage.error(message)
}

function handleCreated() {
  ElMessage.success(t('common.createSuccess'))
  page.value = 1
  void loadAccounts()
}

function handleResetSuccess() {
  ElMessage.success(t('adminAccounts.resetSuccess'))
  void loadAccounts()
}

onMounted(() => {
  loadAccounts()
  applyPagerA11y()
})
</script>

<style scoped lang="scss">
.admin-accounts-page { padding: 1rem; }
.page-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 1rem; }
.page-header h2 { margin: 0 0 0.35rem; }
.page-header p { margin: 0; color: var(--text-secondary); font-size: 0.875rem; }
.filters { margin-bottom: 0.5rem; }
.keyword-input { width: 250px; }
.filter-select { width: 130px; }
.load-error { margin-bottom: 1rem; }
.account-name { font-weight: 600; }
.account-username { color: var(--text-secondary); font-size: 0.75rem; }
.pagination { margin-top: 1rem; justify-content: flex-end; }
@media (max-width: 768px) {
  .keyword-input { width: 100%; }
  .page-header { flex-direction: column; }
}
</style>
