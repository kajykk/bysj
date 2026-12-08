<template>
  <div class="force-password-page">
    <main
      class="force-password-card"
      aria-labelledby="force-password-title"
    >
      <p class="force-password-card__eyebrow">
        {{ t('auth.passwordSecurityEyebrow') }}
      </p>
      <h1 id="force-password-title">
        {{ t('auth.forcePasswordTitle') }}
      </h1>
      <el-alert
        :title="t('auth.forcePasswordAlert')"
        type="warning"
        :closable="false"
        show-icon
      />
      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
        class="force-password-form"
        :class="{ 'force-password-form--complete': passwordChangeCompleted }"
        @submit.prevent
      >
        <el-form-item
          :label="t('auth.fieldCurrentPassword')"
          prop="oldPassword"
        >
          <el-input
            v-model="form.oldPassword"
            type="password"
            show-password
            autocomplete="current-password"
            :placeholder="t('auth.placeholderCurrentPassword')"
            :disabled="passwordChangeCompleted"
          />
        </el-form-item>
        <el-form-item
          :label="t('auth.fieldNewPassword')"
          prop="newPassword"
        >
          <el-input
            v-model="form.newPassword"
            type="password"
            show-password
            autocomplete="new-password"
            :placeholder="t('auth.placeholderRegisterPassword')"
            :disabled="passwordChangeCompleted"
          />
        </el-form-item>
        <el-form-item
          :label="t('auth.fieldConfirmPassword')"
          prop="confirmPassword"
        >
          <el-input
            v-model="form.confirmPassword"
            type="password"
            show-password
            autocomplete="new-password"
            :placeholder="t('auth.placeholderConfirmPassword')"
            :disabled="passwordChangeCompleted"
            @keyup.enter="handleSubmit"
          />
        </el-form-item>
        <p
          v-if="errorMessage"
          class="force-password-error"
          role="alert"
        >
          {{ errorMessage }}
        </p>
        <el-button
          v-if="!passwordChangeCompleted"
          type="primary"
          class="force-password-submit"
          :loading="submitting"
          @click="handleSubmit"
        >
          {{ t('auth.changePasswordAndContinue') }}
        </el-button>
        <el-button
          v-else
          type="primary"
          class="force-password-submit"
          @click="goToLogin"
        >
          {{ t('auth.goToLoginWithNewPassword') }}
        </el-button>
      </el-form>
      <el-button
        link
        class="force-password-logout"
        @click="handleLogout"
      >
        {{ t('layout.logout') }}
      </el-button>
    </main>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import type { FormInstance, FormRules } from 'element-plus'
import { ElMessage } from 'element-plus/es/components/message/index'
import { authApi } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'
import { resolveRoleHome } from '@/router/guard'
import { checkPasswordBytes } from '@/utils/passwordValidation'
import { normalizeHttpErrorInfo } from '@/utils/httpError'

const { t } = useI18n()
const router = useRouter()
const auth = useAuthStore()
const formRef = ref<FormInstance>()
const submitting = ref(false)
const passwordChangeCompleted = ref(false)
const errorMessage = ref('')
const form = reactive({ oldPassword: '', newPassword: '', confirmPassword: '' })

const validateNewPassword = (_rule: unknown, value: string, callback: (error?: Error) => void) => {
  if (!value) {
    callback(new Error(t('auth.ruleRequiredPassword')))
    return
  }
  if (value.length < 8) {
    callback(new Error(t('auth.rulePasswordMin')))
    return
  }
  if (!/^(?=.*[A-Za-z])(?=.*\d).+$/.test(value)) {
    callback(new Error(t('auth.rulePasswordPattern')))
    return
  }
  const byteError = checkPasswordBytes(value)
  if (byteError) {
    callback(new Error(byteError))
    return
  }
  if (value === form.oldPassword) {
    callback(new Error(t('auth.ruleNewPasswordDifferent')))
    return
  }
  callback()
}

const rules: FormRules = {
  oldPassword: [{ required: true, message: t('auth.ruleRequiredPassword'), trigger: 'blur' }],
  newPassword: [{ validator: validateNewPassword, trigger: 'blur' }],
  confirmPassword: [
    {
      validator: (_rule, value, callback) => {
        if (!value) callback(new Error(t('auth.ruleRequiredConfirmPassword')))
        else if (value !== form.newPassword) callback(new Error(t('auth.rulePasswordMismatch')))
        else callback()
      },
      trigger: 'blur',
    },
  ],
}

async function handleSubmit() {
  if (submitting.value || passwordChangeCompleted.value) return
  errorMessage.value = ''
  if (form.newPassword !== form.confirmPassword) {
    errorMessage.value = t('auth.rulePasswordMismatch')
    return
  }
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return
  submitting.value = true
  try {
    await authApi.changePassword({
      old_password: form.oldPassword,
      new_password: form.newPassword,
    })
    passwordChangeCompleted.value = true
    // 立即清空内存中的明文密码；自动重登只保留新密码到本次调用结束。
    form.oldPassword = ''
    form.confirmPassword = ''
    const newPassword = form.newPassword
    form.newPassword = ''
    // 改密接口会撤销旧 access/refresh；用新密码重新登录以取得新会话。
    const data = await auth.login(auth.user?.username || '', newPassword)
    auth.setMustChangePassword(false)
    ElMessage.success(t('auth.passwordChanged'))
    await router.replace(resolveRoleHome(data.user.role))
  } catch (error) {
    errorMessage.value = passwordChangeCompleted.value
      ? t('auth.passwordChangedReloginFailed')
      : normalizeHttpErrorInfo(error, t('auth.changePasswordFailed')).detail
  } finally {
    submitting.value = false
  }
}

async function goToLogin() {
  // 旧 access/refresh 已在改密成功时失效；即使 logout 请求失败也要前往登录。
  try {
    await auth.logout()
  } catch {
    // auth store 的 finally 已清理本地状态；网络/服务端错误不应阻止离开受限页。
  } finally {
    form.newPassword = ''
    await router.replace('/login')
  }
}

async function handleLogout() {
  try {
    await auth.logout()
  } catch {
    // 同上：本地登出已完成，不能让一次 logout 请求失败把用户困在改密页。
  } finally {
    form.oldPassword = ''
    form.newPassword = ''
    form.confirmPassword = ''
    await router.replace('/login')
  }
}
</script>

<style scoped lang="scss">
.force-password-page {
  min-height: 100vh;
  display: grid;
  place-items: center;
  padding: 2rem 1rem;
  background:
    radial-gradient(circle at 15% 15%, color-mix(in srgb, var(--primary-color) 14%, transparent), transparent 36%),
    var(--bg-page, #f4f7fb);
}

.force-password-card {
  width: min(100%, 460px);
  padding: 2rem;
  border: 1px solid var(--border-color);
  border-radius: 18px;
  background: var(--bg-card, #fff);
  box-shadow: var(--shadow-lg, 0 20px 50px rgb(15 23 42 / 12%));
}

.force-password-card__eyebrow {
  margin: 0 0 0.5rem;
  color: var(--primary-color);
  font-size: 0.75rem;
  letter-spacing: 0.1em;
  text-transform: uppercase;
}

h1 {
  margin: 0 0 1rem;
  font-size: 1.65rem;
  color: var(--text-primary);
}

.force-password-form {
  margin-top: 1.5rem;
}

.force-password-submit {
  width: 100%;
}

.force-password-error {
  margin: 0 0 0.75rem;
  color: var(--el-color-danger);
  font-size: 0.875rem;
}

.force-password-logout {
  display: block;
  margin: 1rem auto 0;
}
</style>
