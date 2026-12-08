<template>
  <el-dialog
    :model-value="modelValue"
    :title="t('adminAccounts.resetTitle', { name: account?.username ?? '' })"
    width="460px"
    :close-on-click-modal="false"
    @update:model-value="emit('update:modelValue', $event)"
    @closed="resetForm"
  >
    <el-alert
      :title="t('adminAccounts.resetHint')"
      type="warning"
      :closable="false"
      show-icon
    />
    <el-form
      ref="formRef"
      :model="form"
      :rules="rules"
      label-position="top"
      class="reset-form"
      @submit.prevent
    >
      <el-form-item
        :label="t('adminAccounts.newTemporaryPassword')"
        prop="password"
      >
        <el-input
          v-model="form.password"
          type="password"
          show-password
          autocomplete="new-password"
        />
      </el-form-item>
      <el-form-item
        :label="t('auth.fieldConfirmPassword')"
        prop="confirm"
      >
        <el-input
          v-model="form.confirm"
          type="password"
          show-password
          autocomplete="new-password"
          @keyup.enter="handleSubmit"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="emit('update:modelValue', false)">
        {{ t('common.cancel') }}
      </el-button>
      <el-button
        type="primary"
        :loading="submitting"
        @click="handleSubmit"
      >
        {{ t('adminAccounts.confirmReset') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import type { FormInstance, FormRules } from 'element-plus'
import { adminAccountsApi, type AdminAccount } from '@/api/adminAccounts'
import { checkPasswordBytes } from '@/utils/passwordValidation'
import { normalizeHttpErrorInfo } from '@/utils/httpError'

const props = defineProps<{ modelValue: boolean; account: AdminAccount | null }>()
const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  reset: []
  failed: [message: string]
}>()
const { t } = useI18n()
const formRef = ref<FormInstance>()
const submitting = ref(false)
const form = reactive({ password: '', confirm: '' })

const validatePassword = (_rule: unknown, value: string, callback: (error?: Error) => void) => {
  if (!value) callback(new Error(t('auth.ruleRequiredPassword')))
  else if (value.length < 8 || !/^(?=.*[A-Za-z])(?=.*\d).+$/.test(value)) {
    callback(new Error(t('auth.rulePasswordPattern')))
  } else {
    const error = checkPasswordBytes(value)
    if (error) callback(new Error(error))
    else callback()
  }
}

const rules: FormRules = {
  password: [{ validator: validatePassword, trigger: 'blur' }],
  confirm: [{
    validator: (_rule, value, callback) => {
      if (!value) callback(new Error(t('auth.ruleRequiredConfirmPassword')))
      else if (value !== form.password) callback(new Error(t('auth.rulePasswordMismatch')))
      else callback()
    },
    trigger: 'blur',
  }],
}

function resetForm() {
  form.password = ''
  form.confirm = ''
  formRef.value?.clearValidate()
}

async function handleSubmit() {
  if (!props.account || submitting.value) return
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return
  submitting.value = true
  try {
    await adminAccountsApi.resetPassword(props.account.id, form.password)
    emit('reset')
    emit('update:modelValue', false)
  } catch (error) {
    emit('failed', normalizeHttpErrorInfo(error, t('adminAccounts.resetFailed')).detail)
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.reset-form { margin-top: 1rem; }
</style>
