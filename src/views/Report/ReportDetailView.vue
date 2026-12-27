<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ArrowLeftOutlined, DownloadOutlined } from '@ant-design/icons-vue'
import { useRoute, useRouter } from 'vue-router'
import AppLayout from '@/layouts/AppLayout.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { downloadReportArtifact, exportReport, openReportEventStream, type ReportEventStream } from '@/services/report.service'
import { isApiMode } from '@/api/client'
import { useReportStore } from '@/stores/report'
import { useProjectStore } from '@/stores/project'

const route = useRoute()
const router = useRouter()
const store = useReportStore()
const projectStore = useProjectStore()
const task = computed(
  () => store.tasks.find((item) => item.reportId === route.params.reportId || item.id === route.params.reportId) ?? store.tasks[0],
)
// The route is report_id.  Execution controls and SSE always use the
// separately persisted run_id; the legacy run-id route remains readable.
const effectiveRunId = computed(() => task.value?.runId ?? task.value?.id ?? String(route.params.reportId))
const detail = computed(() => store.selectedRun ?? task.value)
const manualText = ref<Record<string, string>>({})
const error = ref('')
const actionLoading = ref<'pause' | 'resume' | 'cancel' | ''>('')
let eventSource: ReportEventStream | null = null
const statusLabel = (status: string): string =>
  ({
    pending: '待处理',
    ready: '就绪',
    generating: '进行中',
    waiting_source: '等待依赖',
    waiting_user: '等待用户',
    completed: '已完成',
    failed: '失败',
    skipped: '已跳过',
  })[status] ?? status
const canPause = computed(() => ['规划中', '进行中', '等待依赖', '等待用户'].includes(detail.value?.status ?? ''))
const canResume = computed(() => ['已暂停', '等待依赖', '等待用户'].includes(detail.value?.status ?? ''))
const canCancel = computed(() => !['已完成', '失败', '已取消'].includes(detail.value?.status ?? ''))
const runAction = async (action: 'pause' | 'resume' | 'cancel'): Promise<void> => {
  if (!effectiveRunId.value) return
  if (action === 'cancel' && !window.confirm('取消后不会撤销已经产生的远端副作用，确认继续吗？')) return
  actionLoading.value = action
  error.value = ''
  try {
    if (action === 'pause') await store.pause(effectiveRunId.value)
    else if (action === 'resume') await store.resume(effectiveRunId.value)
    else await store.cancel(effectiveRunId.value)
    await store.loadRun(effectiveRunId.value)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '报告任务操作失败'
  } finally {
    actionLoading.value = ''
  }
}
const exportFile = async (): Promise<void> => {
  if (!effectiveRunId.value) return
  error.value = ''
  try {
    const result = await exportReport(effectiveRunId.value, 'docx')
    if (result.artifactId) await downloadReportArtifact(effectiveRunId.value, result.artifactId)
    await store.loadRun(effectiveRunId.value)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '导出请求失败'
  }
}
const downloadArtifact = async (artifactId: string): Promise<void> => {
  if (!effectiveRunId.value) return
  error.value = ''
  try {
    await downloadReportArtifact(effectiveRunId.value, artifactId)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '报告下载失败'
  }
}
const saveOverride = async (sectionKey: string): Promise<void> => {
  if (!effectiveRunId.value || !manualText.value[sectionKey]?.trim()) return
  error.value = ''
  try {
    await store.overrideSection(effectiveRunId.value, sectionKey, manualText.value[sectionKey])
    await store.loadRun(effectiveRunId.value)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '人工修改保存失败'
  }
}
onMounted(async () => {
  if (!projectStore.loaded) await projectStore.loadProjects()
  await store.load(projectStore.currentProject?.id)
  if (isApiMode()) {
    try {
      await store.loadRun(effectiveRunId.value)
      eventSource = openReportEventStream(
        effectiveRunId.value,
        store.events.at(-1)?.sequence ?? 0,
        (event) => {
          store.events.push(event)
          void store.loadRun(effectiveRunId.value)
        },
        (reason) => {
          error.value = reason.message
        },
      )
    } catch (reason) {
      error.value = reason instanceof Error ? reason.message : '报告运行状态加载失败'
    }
  }
})
onBeforeUnmount(() => eventSource?.close())
</script>

<template>
  <AppLayout
    ><div class="report-detail-page">
      <PageHeader
        eyebrow="REPORT DETAIL / 05"
        :title="detail?.name ?? '报告详情'"
        description="查看报告生成任务、章节状态、数据来源与导出选项。"
        ><a-button @click="router.push('/reports')"><ArrowLeftOutlined />返回报告中心</a-button
        ><a-button v-if="canPause" :loading="actionLoading === 'pause'" @click="runAction('pause')">暂停</a-button
        ><a-button v-if="canResume" :loading="actionLoading === 'resume'" @click="runAction('resume')">继续</a-button
        ><a-button v-if="canCancel" danger :loading="actionLoading === 'cancel'" @click="runAction('cancel')">取消任务</a-button
        ><a-button type="primary" @click="exportFile"><DownloadOutlined />导出 Word</a-button></PageHeader
      ><a-alert v-if="error" type="warning" show-icon :message="error" closable @close="error = ''" />
      <div class="detail-grid">
        <div class="detail-main panel">
          <div class="detail-title">
            <div>
              <h2>报告生成进度</h2>
              <p>模板：{{ detail?.template ?? '—' }}　·　项目：{{ detail?.project ?? '—' }}</p>
            </div>
            <StatusTag :value="detail?.status ?? '进行中'" />
          </div>
          <div class="big-progress">
            <i :style="{ width: `${detail?.progress ?? 0}%` }" /><strong>{{ detail?.progress ?? 0 }}%</strong>
          </div>
          <div class="chapter-list">
            <template v-if="store.selectedRun?.sections.length"
              ><div v-for="(chapter, index) in store.selectedRun.sections" :key="chapter.sectionKey" class="chapter-row">
                <span>{{ index + 1 }}</span
                ><strong
                  >{{ chapter.title }}<small v-if="chapter.sourceRefs.length">来源 {{ chapter.sourceRefs.join('、') }}</small></strong
                ><StatusTag :value="statusLabel(chapter.status)" /><b>{{ chapter.progress }}%</b
                ><a-button
                  size="small"
                  :disabled="chapter.manualOverride"
                  @click="store.regenerateSection(store.selectedRun!.id, chapter.sectionKey)"
                  >重新生成</a-button
                ><a-input v-model:value="manualText[chapter.sectionKey]" size="small" placeholder="人工修改" /><a-button
                  size="small"
                  :disabled="chapter.manualOverride"
                  @click="saveOverride(chapter.sectionKey)"
                  >保存修改</a-button
                >
              </div></template
            >
            <div v-else class="empty-report-detail">服务端尚未返回章节明细。</div>
          </div>
          <div v-if="store.selectedRun?.outputArtifacts.length" class="artifact-list">
            <h3>可下载 Artifact</h3>
            <div v-for="artifact in store.selectedRun.outputArtifacts" :key="artifact.id" class="artifact-row">
              <span>{{ artifact.type }} .{{ artifact.format }}</span
              ><StatusTag :value="artifact.status" /><a-button
                size="small"
                :disabled="artifact.status !== 'healthy'"
                @click="downloadArtifact(artifact.id)"
                ><DownloadOutlined />下载</a-button
              >
            </div>
          </div>
        </div>
        <aside class="detail-side panel">
          <h3>任务信息</h3>
          <dl>
            <dt>任务 ID</dt>
            <dd>{{ detail?.id ?? '—' }}</dd>
            <dt>报告类型</dt>
            <dd>服务端运行记录</dd>
            <dt>报告格式</dt>
            <dd>由 Artifact 返回</dd>
            <dt>负责人</dt>
            <dd>服务端记录</dd>
            <dt>创建时间</dt>
            <dd>{{ detail?.createdAt ?? '—' }}</dd>
          </dl>
          <h3>绑定数据</h3>
          <div class="bound-list">
            <span v-if="store.selectedRun">✓ 受控项目数据</span><span v-if="store.selectedRun">✓ Citation / Evidence</span
            ><span v-if="store.selectedRun">✓ Workflow Artifact</span><span v-if="store.selectedRun">✓ Fact Validation</span
            ><span v-if="!store.selectedRun">服务端尚未返回运行绑定信息</span><a-button block @click="exportFile">导出 DOCX</a-button>
          </div>
        </aside>
      </div>
    </div></AppLayout
  >
</template>

<style scoped lang="scss">
.report-detail-page {
  height: 100%;
  overflow: auto;
  padding: 30px 6vw 45px;
}
.detail-grid {
  display: grid;
  max-width: 1300px;
  grid-template-columns: minmax(0, 1fr) 300px;
  gap: 13px;
  margin: 0 auto;
}
.detail-main,
.detail-side {
  padding: 18px;
  box-shadow: none;
}
.detail-title {
  display: flex;
  justify-content: space-between;
}
.detail-title h2 {
  margin: 0 0 7px;
  color: var(--q-text-primary);
  font-size: 17px;
}
.detail-title p {
  margin: 0;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.big-progress {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 27px 0;
}
.big-progress i {
  display: block;
  height: 9px;
  flex: 1;
  border-radius: 6px;
  background: var(--q-status-active-gradient);
}
.big-progress strong {
  color: var(--q-primary-hover);
  font-size: 16px;
}
.chapter-list div {
  display: grid;
  grid-template-columns: 34px minmax(0, 1fr) auto 44px auto minmax(120px, 0.7fr) auto;
  align-items: center;
  gap: 8px;
  padding: 13px 4px;
  border-top: 1px solid var(--q-border);
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
}
.chapter-list div > span {
  display: grid;
  width: 24px;
  height: 24px;
  place-items: center;
  border-radius: 50%;
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
}
.chapter-list strong {
  color: var(--q-text-body);
  font-weight: 400;
}
.chapter-list strong small {
  display: block;
  margin-top: 3px;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.chapter-list b {
  color: var(--q-text-secondary);
  font-weight: 400;
  text-align: right;
}
.detail-side h3 {
  margin: 0 0 15px;
  color: var(--q-text-primary);
  font-size: 14px;
}
.detail-side h3:nth-of-type(2) {
  margin-top: 26px;
}
.detail-side dl {
  display: grid;
  grid-template-columns: 80px 1fr;
  gap: 12px 10px;
  margin: 0;
  font-size: var(--q-meta-size);
}
.detail-side dt {
  color: var(--q-text-secondary);
}
.detail-side dd {
  margin: 0;
  color: var(--q-text-body);
}
.bound-list {
  display: grid;
  gap: 8px;
  color: var(--q-success);
  font-size: var(--q-meta-size);
}
</style>
