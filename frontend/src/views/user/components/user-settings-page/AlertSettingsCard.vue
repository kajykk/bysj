<template>
  <el-card>
    <template #header>
      <span class="card-title">{{ t('userSettings.alert.title') }}</span>
    </template>
    <div
      v-if="settingsLoading"
      class="skeleton-padding"
    >
      <SkeletonScreen
        :rows="4"
        variant="text"
      />
    </div>
    <el-form
      v-else
      :model="settingsForm"
      label-width="120px"
    >
      <el-alert
        v-if="serverNotice"
        class="effectiveness-notice"
        type="warning"
        :closable="false"
        show-icon
        :title="serverNotice"
        data-testid="server-effectiveness-notice"
      />
      <el-alert
        v-if="hasUnknownEffectiveness"
        class="effectiveness-notice"
        type="info"
        :closable="false"
        show-icon
        :title="t('userSettings.alert.unknownNotice')"
        data-testid="unknown-effectiveness-notice"
      />
      <el-form-item :label="t('userSettings.alert.channels')">
        <div class="setting-control">
          <el-checkbox-group
            v-model="settingsForm.notify_channels"
            :disabled="effectiveSettings.notify_channels === false"
          >
            <el-checkbox
              :label="t('userSettings.alert.channelInApp')"
              value="in_app"
            />
            <el-checkbox
              :label="t('userSettings.alert.channelEmail')"
              value="email"
            />
            <el-checkbox
              :label="t('userSettings.alert.channelSms')"
              value="sms"
            />
          </el-checkbox-group>
          <p
            class="setting-status"
            :class="{ 'setting-status--ineffective': effectiveSettings.notify_channels === false }"
            data-testid="channels-effectiveness"
          >
            {{ effectivenessText('channels') }}
          </p>
        </div>
      </el-form-item>
      <el-form-item :label="t('userSettings.alert.thresholdLevel')">
        <div class="setting-control">
          <el-select
            v-model="settingsForm.threshold_level"
            style="width: 200px"
            :disabled="effectiveSettings.threshold_level === false"
          >
            <el-option
              :label="t('userSettings.alert.level1')"
              :value="1"
            />
            <el-option
              :label="t('userSettings.alert.level2')"
              :value="2"
            />
            <el-option
              :label="t('userSettings.alert.level3')"
              :value="3"
            />
            <el-option
              :label="t('userSettings.alert.level4')"
              :value="4"
            />
          </el-select>
          <p
            class="setting-status"
            :class="{ 'setting-status--ineffective': effectiveSettings.threshold_level === false }"
            data-testid="threshold-effectiveness"
          >
            {{ effectivenessText('threshold') }}
          </p>
        </div>
      </el-form-item>
      <el-form-item :label="t('userSettings.alert.quietHours')">
        <div class="setting-control">
          <div class="quiet-hours-row">
            <el-time-select
              v-model="settingsForm.quiet_hours_start"
              :max-time="settingsForm.quiet_hours_end"
              :placeholder="t('userSettings.alert.start')"
              :disabled="effectiveSettings.quiet_hours === false"
              start="00:00"
              step="00:30"
              end="23:30"
            />
            <span>{{ t('userSettings.alert.to') }}</span>
            <el-time-select
              v-model="settingsForm.quiet_hours_end"
              :min-time="settingsForm.quiet_hours_start"
              :placeholder="t('userSettings.alert.end')"
              :disabled="effectiveSettings.quiet_hours === false"
              start="00:00"
              step="00:30"
              end="23:30"
            />
          </div>
          <p
            class="setting-status"
            :class="{ 'setting-status--ineffective': effectiveSettings.quiet_hours === false }"
            data-testid="quiet-hours-effectiveness"
          >
            {{ effectivenessText('quietHours') }}
          </p>
        </div>
      </el-form-item>
      <el-form-item>
        <el-button
          type="primary"
          :loading="settingsSaving"
          @click="saveSettings"
        >
          {{ t('userSettings.alert.save') }}
        </el-button>
        <el-button
          class="reset-btn"
          @click="resetSettingsForm"
        >
          {{ t('userSettings.alert.reset') }}
        </el-button>
      </el-form-item>
    </el-form>
  </el-card>
</template>

<script setup lang="ts">
defineOptions({ name: 'AlertSettingsCard' })
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { userApi, type WarningEffectiveSettings } from '@/api/userApi'
import SkeletonScreen from '@/components/common/SkeletonScreen.vue'
import { normalizeHttpError } from '@/utils/errorPolicy'

const { t } = useI18n()

const settingsLoading = ref(true)
const settingsSaving = ref(false)
const serverNotice = ref('')
const effectiveSettings = reactive<WarningEffectiveSettings>({})
const settingsForm = reactive({
  notify_channels: ['in_app'] as string[],
  threshold_level: 2,
  quiet_hours_start: '' as string | null,
  quiet_hours_end: '' as string | null
})

const channelKeys = ['in_app', 'email', 'sms', 'websocket'] as const

type EffectivenessKey = 'threshold' | 'quietHours' | 'channels'

const effectivenessConfig = {
  threshold: {
    field: 'threshold_level',
    effectiveKey: 'thresholdEffective',
    ineffectiveKey: 'thresholdNotEffective'
  },
  quietHours: {
    field: 'quiet_hours',
    effectiveKey: 'quietHoursEffective',
    ineffectiveKey: 'quietHoursNotEffective'
  },
  channels: {
    field: 'notify_channels',
    effectiveKey: 'channelsEffective',
    ineffectiveKey: 'channelsNotEffective'
  }
} as const satisfies Record<EffectivenessKey, {
  field: keyof WarningEffectiveSettings
  effectiveKey: string
  ineffectiveKey: string
}>

const hasUnknownEffectiveness = computed(() =>
  Object.values(effectiveSettings).some((value) => typeof value !== 'boolean')
)

const effectivenessText = (key: EffectivenessKey): string => {
  const config = effectivenessConfig[key]
  const effective = effectiveSettings[config.field]
  if (effective === true) return t(`userSettings.alert.${config.effectiveKey}`)
  if (effective === false) return t(`userSettings.alert.${config.ineffectiveKey}`)
  return t('userSettings.alert.statusUnknown')
}

const channelsToRecord = (channels: string[]): Record<string, boolean> => {
  const result: Record<string, boolean> = { in_app: false, email: false, sms: false, websocket: false }
  for (const key of channelKeys) {
    result[key] = channels.includes(key)
  }
  return result
}

const recordToChannels = (record: Record<string, boolean> | null | undefined): string[] => {
  if (!record) return ['in_app']
  return channelKeys.filter((key) => Boolean(record[key]))
}

const loadSettings = async () => {
  settingsLoading.value = true
  try {
    const data = await userApi.getWarningSettings()
    settingsForm.notify_channels = recordToChannels(data.notify_channels)
    settingsForm.threshold_level = data.threshold_level || 2
    settingsForm.quiet_hours_start = data.quiet_hours_start || ''
    settingsForm.quiet_hours_end = data.quiet_hours_end || ''
    effectiveSettings.threshold_level = data.effective?.threshold_level
    effectiveSettings.quiet_hours = data.effective?.quiet_hours
    effectiveSettings.notify_channels = data.effective?.notify_channels
    serverNotice.value = data.not_effective_notice?.trim() || ''
  } catch (error) {
    ElMessage.error(normalizeHttpError(error, t('userSettings.alert.loadFailed')).detail)
  } finally {
    settingsLoading.value = false
  }
}

const saveSettings = async () => {
  settingsSaving.value = true
  try {
    // R05：只提交真正生效的字段。被禁用的字段（effective === false）不进入请求体，
    // 避免把「仅保存、不生效」的偏好当成生效配置回写；历史值仍照常回显与展示。
    // effective 缺失（undefined）表示服务端未声明，控件未禁用，按可编辑字段提交。
    const payload: {
      threshold_level: number
      notify_channels?: Record<string, boolean>
      quiet_hours_start?: string
      quiet_hours_end?: string
    } = { threshold_level: settingsForm.threshold_level }

    if (effectiveSettings.notify_channels !== false) {
      payload.notify_channels = channelsToRecord(settingsForm.notify_channels)
    }
    if (effectiveSettings.quiet_hours !== false) {
      payload.quiet_hours_start = settingsForm.quiet_hours_start || undefined
      payload.quiet_hours_end = settingsForm.quiet_hours_end || undefined
    }

    await userApi.updateWarningSettings(payload)
    ElMessage.success(t('userSettings.alert.saved'))
  } catch (error) {
    ElMessage.error(normalizeHttpError(error, t('userSettings.alert.saveFailed')).detail)
  } finally {
    settingsSaving.value = false
  }
}

const resetSettingsForm = () => {
  // 只重置当前可编辑项；未生效字段被禁用时保留已保存值，避免重置后
  // 在用户不知情的情况下覆盖服务端偏好。
  if (effectiveSettings.notify_channels !== false) {
    settingsForm.notify_channels = ['in_app']
  }
  if (effectiveSettings.threshold_level !== false) {
    settingsForm.threshold_level = 2
  }
  if (effectiveSettings.quiet_hours !== false) {
    settingsForm.quiet_hours_start = ''
    settingsForm.quiet_hours_end = ''
  }
}

onMounted(() => {
  loadSettings()
})
</script>

<style scoped>
.card-title {
  font-weight: var(--font-weight-semibold);
}

.skeleton-padding {
  padding: var(--spacing-xl);
}

.effectiveness-notice {
  margin-bottom: var(--spacing-md);
}

.setting-control {
  width: 100%;
  min-width: 0;
}

.setting-status {
  margin: var(--spacing-xs) 0 0;
  color: var(--text-secondary);
  font-size: var(--font-size-extra-small);
  line-height: 1.5;
}

.setting-status--ineffective {
  color: var(--warning-color);
}

.quiet-hours-row {
  display: flex;
  gap: var(--spacing-sm);
  align-items: center;
}

.reset-btn {
  margin-left: var(--spacing-sm);
}

@media (max-width: 768px) {
  .quiet-hours-row {
    flex-direction: column;
    align-items: stretch;
    gap: var(--spacing-xs);
  }
}
</style>
