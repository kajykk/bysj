<template>
  <el-dialog
    :model-value="modelValue"
    :title="t('adminAccounts.createTitle')"
    width="540px"
    :close-on-click-modal="false"
    @update:model-value="emit('update:modelValue', $event)"
    @closed="resetForm"
  >
    <el-form
      ref="formRef"
      :model="form"
      :rules="rules"
      label-width="110px"
    >
      <el-form-item
        :label="t('adminAccounts.username')"
        prop="username"
      >
        <el-input
          v-model="form.username"
          autocomplete="off"
        />
      </el-form-item>
      <el-form-item
        :label="t('adminAccounts.email')"
        prop="email"
      >
        <el-input
          v-model="form.email"
          autocomplete="off"
        />
      </el-form-item>
      <el-form-item
        :label="t('adminAccounts.role')"
        prop="role"
      >
        <el-select
          v-model="form.role"
          class="full-width"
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
            v-if="canCreateAdmin"
            :label="t('role.admin')"
            value="admin"
          />
        </el-select>
      </el-form-item>
      <el-form-item
        :label="t('adminAccounts.nickname')"
        prop="nickname"
      >
        <el-input v-model="form.nickname" />
      </el-form-item>
      <template v-if="form.role === 'counselor'">
        <el-form-item
          :label="t('adminAccounts.licenseNumber')"
          prop="licenseNumber"
        >
          <el-input v-model="form.licenseNumber" />
        </el-form-item>
        <el-form-item
          :label="t('adminAccounts.specialty')"
          prop="specialty"
        >
          <el-input v-model="form.specialty" />
        </el-form-item>
      </template>
      <el-form-item
        :label="t('adminAccounts.temporaryPassword')"
        prop="password"
      >
        <el-input
          v-model="form.password"
          type="password"
          show-password
          autocomplete="new-password"
        />
      </el-form-item>
      <el-alert
        :title="t('adminAccounts.temporaryPasswordHint')"
        type="info"
        :closable="false"
      />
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
        {{ t('common.create') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import type { FormInstance, FormRules } from 'element-plus'
import { adminAccountsApi, type AccountCreatePayload, type AccountRole } from '@/api/adminAccounts'
import { checkPasswordBytes } from '@/utils/passwordValidation'
import { normalizeHttpErrorInfo } from '@/utils/httpError'

const props = defineProps<{ modelValue: boolean; canCreateAdmin: boolean }>()
const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  created: []
  failed: [message: string]
}>()
const { t } = useI18n()
const formRef = ref<FormInstance>()
const submitting = ref(false)
const form = reactive({
  username: '',
  email: '',
  role: 'user' as AccountRole,
  nickname: '',
  licenseNumber: '',
  specialty: '',
  password: '',
})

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
  username: [
    { required: true, message: t('auth.ruleRequiredUsername'), trigger: 'blur' },
    { min: 3, max: 50, message: t('adminAccounts.usernameLength'), trigger: 'blur' },
  ],
  email: [
    { required: true, message: t('auth.ruleRequiredEmail'), trigger: 'blur' },
    { type: 'email', message: t('auth.ruleEmailFormat'), trigger: ['blur', 'change'] },
  ],
  role: [{ required: true, message: t('auth.ruleRequiredRole'), trigger: 'change' }],
  password: [{ validator: validatePassword, trigger: 'blur' }],
}

watch(() => props.canCreateAdmin, (allowed) => {
  if (!allowed && form.role === 'admin') form.role = 'user'
})

function resetForm() {
  formRef.value?.resetFields()
  Object.assign(form, {
    username: '', email: '', role: 'user', nickname: '', licenseNumber: '', specialty: '', password: '',
  })
}

async function handleSubmit() {
  if (submitting.value) return
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return
  submitting.value = true
  try {
    const payload: AccountCreatePayload = {
      username: form.username.trim(),
      email: form.email.trim(),
      password: form.password,
      role: form.role,
      nickname: form.nickname.trim() || undefined,
      license_number: form.role === 'counselor' ? form.licenseNumber.trim() || undefined : undefined,
      specialty: form.role === 'counselor' ? form.specialty.trim() || undefined : undefined,
    }
    await adminAccountsApi.create(payload)
    emit('created')
    emit('update:modelValue', false)
  } catch (error) {
    emit('failed', normalizeHttpErrorInfo(error, t('adminAccounts.createFailed')).detail)
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.full-width { width: 100%; }
</style>
