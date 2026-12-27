<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { FileTextOutlined, PauseOutlined, StopOutlined } from '@ant-design/icons-vue'
import { useRouter } from 'vue-router'
import type { ReportTaskPayload } from '@/types'
import { useReportStore } from '@/stores/report'
const props = withDefaults(defineProps<{ payload: ReportTaskPayload; compact?: boolean }>(), { compact: false })
const router = useRouter()
const store = useReportStore()
const busy = ref(false)
const error = ref('')
const activeRunId = ref(props.payload.runId)
watch(
  () => props.payload.runId,
  (runId) => {
    if (runId) activeRunId.value = runId
  },
)
const runId = computed(() => activeRunId.value ?? props.payload.runId)
const canGenerate = computed(() =>
  Boolean(props.payload.planId && props.payload.projectId && props.payload.requiresGeneration && !activeRunId.value),
)
const statusLabel = computed(() => {
  const labels = {
    pending: '待生成',
    running: '生成中',
    waiting_dependency: '等待资料',
    waiting_user: '待确认',
    completed: '已完成',
    failed: '生成失败',
    cancelled: '已停止',
  }
  return props.payload.status ? labels[props.payload.status] : canGenerate.value ? '待生成' : '生成中'
})
const generate = async (): Promise<void> => {
  if (!canGenerate.value || !props.payload.planId || !props.payload.projectId) {
    error.value = '报告规划尚未满足生成条件，请先补充缺少的资料'
    return
  }
  busy.value = true
  error.value = ''
  try {
    const result = await store.startGeneration({
      planId: props.payload.planId,
      projectId: props.payload.projectId,
      reportId: props.payload.reportId,
    })
    activeRunId.value = result.runId
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '报告生成任务提交失败'
  } finally {
    busy.value = false
  }
}
const changeRun = async (action: 'pause' | 'cancel'): Promise<void> => {
  if (!runId.value) {
    error.value = '当前卡片尚未绑定 ReportRun，无法执行控制操作'
    return
  }
  busy.value = true
  error.value = ''
  try {
    if (action === 'pause') await store.pause(runId.value)
    else await store.cancel(runId.value)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '报告任务控制失败'
  } finally {
    busy.value = false
  }
}
const openReview = (): void => {
  if (props.payload.reportId || runId.value) {
    void router.push(`/reports/${props.payload.reportId ?? runId.value}`)
  } else error.value = '当前卡片尚未绑定 ReportRun，无法打开审阅页'
}
</script>

<template>
  <div class="report-card" :class="{ compact }">
    <div class="report-head">
      <span class="report-icon"><FileTextOutlined /></span>
      <div>
        <strong>{{ compact ? '报告生成任务' : '报告生成配置' }}</strong
        ><small>{{ payload.template }} · {{ payload.project }}</small>
        <small v-if="compact" class="report-status">{{ statusLabel }}</small>
      </div>
    </div>
    <div v-if="!compact" class="bound-sources">
      <span v-for="source in payload.boundSources" :key="source">✓ {{ source }}</span>
      <span v-if="!payload.boundSources.length" class="source-missing">等待项目资料解析</span>
    </div>
    <div v-if="!compact && payload.missingRequirements?.length" class="report-dependencies">
      <strong>待补充依赖</strong>
      <span v-for="item in payload.missingRequirements" :key="item">{{ item }}</span>
    </div>
    <div class="report-progress-head">
      <strong>报告生成进度</strong><b>{{ payload.progress }}%</b>
      <div v-if="!compact">
        <a-button v-if="canGenerate" type="primary" size="small" :loading="busy" @click="void generate()">开始生成</a-button
        ><a-button v-if="runId" size="small" :loading="busy" @click="changeRun('pause')"><PauseOutlined />暂停生成</a-button
        ><a-button v-if="runId" size="small" :loading="busy" @click="changeRun('cancel')"><StopOutlined />停止生成</a-button>
      </div>
    </div>
    <div class="report-progress"><i :style="{ width: `${payload.progress}%` }" /></div>
    <div v-if="!compact" class="report-chapters">
      <div v-for="chapter in payload.chapters" :key="chapter.title">
        <span>{{
          chapter.status === 'completed' ? '✓' : chapter.status === 'running' ? '●' : chapter.status === 'failed' ? '!' : '○'
        }}</span
        ><strong>{{ chapter.title }}</strong
        ><b>{{ chapter.progress }}%</b>
      </div>
    </div>
    <p v-if="error" class="report-error">{{ error }}</p>
    <div class="report-actions" :class="{ compact }">
      <a-button v-if="compact && canGenerate" type="primary" :loading="busy" @click="void generate()">开始生成</a-button>
      <a-button v-else type="primary" @click="openReview">{{ runId ? '查看任务详情' : '查看报告' }}</a-button>
    </div>
  </div>
</template>

<style scoped lang="scss">
.report-card {
  margin: 0 0 14px 32px;
  padding: 12px;
  border: 1px solid var(--q-border-strong);
  border-radius: 8px;
  background: var(--q-bg-surface-soft);
}
.report-card.compact {
  margin: 0;
  padding: 10px;
  border-color: var(--q-border);
  background: var(--q-bg-surface);
}
.report-status {
  color: var(--q-primary-hover) !important;
}
.report-head {
  display: flex;
  align-items: center;
  gap: 9px;
}
.report-icon {
  display: grid;
  width: 29px;
  height: 29px;
  place-items: center;
  border-radius: 7px;
  color: #f3c56e;
  background: rgba(243, 181, 71, 0.18);
}
.report-head div {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.report-head strong {
  color: var(--q-text-primary);
  font-size: 12px;
}
.report-head small {
  color: var(--q-text-muted);
  font-size: 10px;
}
.bound-sources {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 12px 0;
  padding: 9px;
  border-top: 1px solid var(--q-border);
  border-bottom: 1px solid var(--q-border);
}
.bound-sources span {
  padding: 3px 6px;
  border-radius: 3px;
  color: var(--q-success);
  background: var(--q-success-bg);
  font-size: 10px;
}
.bound-sources .source-missing {
  color: var(--q-text-muted);
  background: var(--q-bg-surface);
}
.report-dependencies {
  display: grid;
  gap: 4px;
  margin: 8px 0;
  padding: 8px;
  border: 1px solid var(--q-warning);
  border-radius: 5px;
  color: var(--q-warning);
  font-size: 10px;
}
.report-dependencies span {
  color: var(--q-text-secondary);
}
.report-progress-head {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--q-text-secondary);
  font-size: 10px;
}
.report-progress-head strong {
  flex: 1;
  color: var(--q-text-primary);
}
.report-progress-head b {
  color: var(--q-primary-hover);
}
.report-progress-head div {
  display: flex;
  gap: 4px;
}
.report-progress-head .ant-btn {
  padding: 0 5px;
  font-size: 9px;
}
.report-progress {
  height: 6px;
  margin: 9px 0;
  overflow: hidden;
  border-radius: 4px;
  background: var(--q-status-active-bg);
}
.report-progress i {
  display: block;
  height: 100%;
  background: var(--q-primary);
}
.report-chapters {
  display: grid;
  gap: 5px;
}
.report-chapters div {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 5px 0;
  color: var(--q-text-muted);
  font-size: 10px;
}
.report-chapters strong {
  flex: 1;
  color: var(--q-text-secondary);
  font-weight: 400;
}
.report-chapters span {
  color: var(--q-success);
}
.report-chapters b {
  color: var(--q-text-muted);
  font-weight: 400;
}
.report-error {
  margin: 8px 0;
  color: var(--q-error);
  font-size: 10px;
}
.report-actions {
  display: flex;
  gap: 6px;
  margin-top: 8px;
}
.report-actions.compact {
  justify-content: flex-end;
  margin-top: 8px;
}
.report-actions .ant-btn {
  font-size: 10px;
}
</style>
