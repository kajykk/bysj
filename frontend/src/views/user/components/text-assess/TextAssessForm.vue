<template>
  <div>
    <el-card>
      <el-form
        :model="textForm"
        label-width="100px"
        class="form-max-width"
      >
        <el-form-item :label="t('textAssess.entryTypeLabel')">
          <el-select
            v-model="textForm.entry_type"
            class="full-width"
          >
            <el-option
              :label="t('textAssess.entryTypeDiary')"
              value="diary"
            />
            <el-option
              :label="t('textAssess.entryTypeSocial')"
              value="social"
            />
            <el-option
              :label="t('textAssess.entryTypeVent')"
              value="vent"
            />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('textAssess.contentLabel')">
          <el-input
            v-model="textForm.content"
            type="textarea"
            :rows="6"
            :placeholder="t('textAssess.contentPlaceholder')"
            maxlength="5000"
            show-word-limit
          />
        </el-form-item>
        <el-form-item :label="t('textAssess.emotionTagsLabel')">
          <el-select
            v-model="textForm.emotion_tags"
            multiple
            allow-create
            class="full-width"
            :placeholder="t('textAssess.emotionTagsPlaceholder')"
          >
            <el-option
              :label="t('textAssess.emotionAnxiety')"
              value="anxiety"
            >
              <el-tag
                type="warning"
                size="small"
              >
                {{ t('textAssess.emotionAnxiety') }}
              </el-tag>
            </el-option>
            <el-option
              :label="t('textAssess.emotionDepression')"
              value="depression"
            >
              <el-tag
                type="danger"
                size="small"
              >
                {{ t('textAssess.emotionDepression') }}
              </el-tag>
            </el-option>
            <el-option
              :label="t('textAssess.emotionAnger')"
              value="anger"
            >
              <el-tag
                type="danger"
                size="small"
                effect="light"
              >
                {{ t('textAssess.emotionAnger') }}
              </el-tag>
            </el-option>
            <el-option
              :label="t('textAssess.emotionCalm')"
              value="calm"
            >
              <el-tag
                type="success"
                size="small"
              >
                {{ t('textAssess.emotionCalm') }}
              </el-tag>
            </el-option>
            <el-option
              :label="t('textAssess.emotionHappy')"
              value="happy"
            >
              <el-tag
                type="success"
                size="small"
                effect="light"
              >
                {{ t('textAssess.emotionHappy') }}
              </el-tag>
            </el-option>
            <el-option
              :label="t('textAssess.emotionSad')"
              value="sad"
            >
              <el-tag
                type="info"
                size="small"
              >
                {{ t('textAssess.emotionSad') }}
              </el-tag>
            </el-option>
          </el-select>
        </el-form-item>
        <el-form-item :label="t('textAssess.moodScoreLabel')">
          <el-rate
            v-model="textForm.mood_score"
            :max="5"
            show-score
          />
        </el-form-item>
        <el-form-item>
          <el-button
            type="primary"
            :loading="textSubmitting"
            :disabled="!textForm.content.trim()"
            @click="submitText"
          >
            {{ t('textAssess.submitBtn') }}
          </el-button>
          <el-button
            v-if="canUse"
            class="btn-ml"
            type="success"
            :loading="textPredictSubmitting"
            :disabled="!textForm.content.trim()"
            @click="submitTextPredict"
          >
            {{ t('textAssess.predictBtn') }}
          </el-button>
          <!-- AUDIT-2026-10-01（决策三 P6）：接入 POST /user/data/draft，长文本中断可续填 -->
          <el-button
            class="btn-ml"
            :loading="draftSaving"
            :disabled="!textForm.content.trim()"
            @click="saveDraft"
          >
            {{ t('textAssess.saveDraftBtn') }}
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <TextAnalyzeResultCard :result="textResult" />
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import { userApi } from '@/api/userApi'
import { modelApi, type TextPredictModelResult } from '@/api/modelApi'
import type { TextAnalyzeResult, TextReviewStatus } from '@/api/userRiskApi'
import { normalizeHttpError } from '@/utils/errorPolicy'
import { formatDate } from '@/utils/formatUtils'
import type { TextPredictionHistoryItem } from '../composables/useTextPredictionHistory'
import TextAnalyzeResultCard from './TextAnalyzeResultCard.vue'

interface Props {
  canUse: boolean
}

defineProps<Props>()
const emit = defineEmits<{
  submitted: [data: { text: string }]
  // R01：第二个参数透传人工复核登记状态，供结果面板展示
  analyzed: [
    item: TextPredictionHistoryItem,
    review?: { status?: TextReviewStatus | null; required?: boolean | null }
  ]
  predicted: [payload: { result: TextPredictModelResult; item: TextPredictionHistoryItem }]
}>()

const { t } = useI18n()
let isUnmounted = false

const textForm = reactive({
  entry_type: 'diary', content: '', emotion_tags: [] as string[], mood_score: 3
})
const textSubmitting = ref(false)
const textPredictSubmitting = ref(false)
const textResult = ref<TextAnalyzeResult | null>(null)

// SEC-FIX (M8): 提交成功后清空输入, 避免误触重复提交
const resetTextForm = () => {
  textForm.content = ''
  textForm.emotion_tags = []
  textForm.mood_score = 3
}

const submitText = async () => {
  if (!textForm.content.trim()) return
  textSubmitting.value = true
  try {
    textResult.value = await userApi.analyzeText({
      entry_type: textForm.entry_type,
      content: textForm.content,
      emotion_tags: textForm.emotion_tags,
      mood_score: textForm.mood_score
    })

    emit('analyzed', {
      // ISS-017 修复：标记 source: 'text' 表示由文本分析伪造的预测字段，便于后续按来源过滤
      prediction: textResult.value.sentiment_label === 'negative' ? 1 : 0,
      // 此 prediction 由融合后的 sentiment_label 反推，不是模型原始判定
      label_source: 'fused',
      probability: Math.min(Math.max(textResult.value.sentiment_score, 0), 1),
      sentiment_label: textResult.value.sentiment_label,
      sentiment_score: textResult.value.sentiment_score,
      model_used: 'text_analyze',
      time: formatDate(new Date()),
      content_preview: textForm.content.trim().slice(0, 60),
      source: 'text'
    }, {
      status: textResult.value.review_status,
      required: textResult.value.review_required
    })

    ElMessage.success(t('textAssess.analyzeSuccess'))

    if (!isUnmounted) {
      emit('submitted', { text: textForm.content.trim() })
    }
    // SEC-FIX (M8): 提交成功后重置输入 (emit 在重置前, 确保父组件拿到原文)
    resetTextForm()
  } catch (error) {
    ElMessage.error(normalizeHttpError(error, t('textAssess.analyzeFailed')).detail)
  } finally {
    textSubmitting.value = false
  }
}

const submitTextPredict = async () => {
  if (!textForm.content.trim()) return
  textPredictSubmitting.value = true
  try {
    const result = await modelApi.predictTextModel(textForm.content)

    const item: TextPredictionHistoryItem = {
      ...result,
      time: formatDate(new Date()),
      content_preview: textForm.content.trim().slice(0, 60),
      // ISS-017 修复：标记 source: 'model' 表示真实模型预测结果
      source: 'model',
      // prediction 直接来自 /model/predict/text，未融合（与日记流的 'fused' 区分）
      label_source: 'ml'
    }
    emit('predicted', { result, item })

    ElMessage.success(t('textAssess.predictSuccess'))
    // SEC-FIX (M8): 提交成功后重置输入
    resetTextForm()
  } catch (error) {
    ElMessage.error(normalizeHttpError(error, t('textAssess.predictFailed')).detail)
  } finally {
    textPredictSubmitting.value = false
  }
}

// ── AUDIT-2026-10-01（决策三 P6）：文本填报草稿（POST/GET /user/data/draft）──
// draft_type 为前端与后端约定的自由串（1-50 字符），固定用于文本评估场景
const TEXT_DRAFT_TYPE = 'text_assessment'
const draftSaving = ref(false)

const saveDraft = async () => {
  if (!textForm.content.trim()) return
  draftSaving.value = true
  try {
    await userApi.saveDraft(TEXT_DRAFT_TYPE, {
      entry_type: textForm.entry_type,
      content: textForm.content,
      emotion_tags: textForm.emotion_tags,
      mood_score: textForm.mood_score
    })
    ElMessage.success(t('textAssess.saveDraftSuccess'))
  } catch (error) {
    ElMessage.error(normalizeHttpError(error, t('textAssess.saveDraftFailed')).detail)
  } finally {
    draftSaving.value = false
  }
}

/** 把草稿 payload 安全地写回表单：字段类型不符时保留当前值，不盲目信任存量数据 */
const applyDraftPayload = (payload: Record<string, unknown>) => {
  if (typeof payload.entry_type === 'string' && ['diary', 'social', 'vent'].includes(payload.entry_type)) {
    textForm.entry_type = payload.entry_type
  }
  if (typeof payload.content === 'string') {
    textForm.content = payload.content.slice(0, 500)
  }
  if (Array.isArray(payload.emotion_tags)) {
    textForm.emotion_tags = payload.emotion_tags.filter((tag): tag is string => typeof tag === 'string')
  }
  if (typeof payload.mood_score === 'number' && payload.mood_score >= 1 && payload.mood_score <= 5) {
    textForm.mood_score = Math.round(payload.mood_score)
  }
}

const loadDraft = async () => {
  try {
    const draft = await userApi.getDraft(TEXT_DRAFT_TYPE)
    const payload = draft?.data_payload ?? {}
    if (typeof payload.content !== 'string' || !payload.content.trim()) return
    try {
      await ElMessageBox.confirm(t('textAssess.restoreFoundMsg'), t('textAssess.restoreFoundTitle'), {
        confirmButtonText: t('textAssess.restoreYes'),
        cancelButtonText: t('textAssess.restoreNo'),
        type: 'info'
      })
      applyDraftPayload(payload)
      ElMessage.success(t('textAssess.draftRestored'))
    } catch {
      // 用户选择放弃：用空内容覆盖后端草稿，避免下次进入重复询问
      textForm.content = ''
      userApi.saveDraft(TEXT_DRAFT_TYPE, { content: '' }).catch(() => {
        // 覆盖失败只影响下次是否重复询问，不打断当前流程
      })
    }
  } catch {
    // 草稿读取失败（网络/5xx）静默跳过：草稿恢复是非关键路径，不阻塞评估主流程
  }
}

onMounted(() => {
  loadDraft()
})

onUnmounted(() => {
  isUnmounted = true
})
</script>

<style scoped>
/* VIS-P3-01 修复：内联样式收敛为样式类 + 设计令牌 */
.form-max-width {
  max-width: 600px;
}

.full-width {
  width: 100%;
}

.btn-ml {
  margin-left: var(--spacing-sm);
}
</style>
