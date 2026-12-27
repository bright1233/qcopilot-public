<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppLayout from '@/layouts/AppLayout.vue'
import { useKnowledgeStore } from '@/stores/knowledge'
import { useProjectStore } from '@/stores/project'
import {
  cancelKnowledgePipelineRun,
  getKnowledgePipelineRuns,
  retryKnowledgePipelineRun,
  type KnowledgePipelineRunDetail,
} from '@/services/knowledge.service'

const route = useRoute()
const router = useRouter()
const store = useKnowledgeStore()
const projectStore = useProjectStore()
const knowledgeId = computed(() => String(route.params.knowledgeId ?? ''))
const selected = computed(() => store.bases.find((item) => item.id === knowledgeId.value))
const runs = ref<KnowledgePipelineRunDetail[]>([])
const loading = ref(false)
const error = ref('')
const stageLabel: Record<string, string> = {
  source: '来源',
  parse: '解析',
  clean: '清洗',
  structure: '结构',
  chunk: '分块',
  embedding: '向量化',
  index: '索引',
  publish: '发布',
}
const statusLabel: Record<string, string> = {
  queued: '排队中',
  running: '运行中',
  completed: '已完成',
  ready: '已完成',
  waiting_review: '待审阅',
  failed: '失败',
  cancelled: '已取消',
}
const formatTime = (value?: string | null): string => (value ? new Date(value).toLocaleString() : '—')
const cancelRun = async (run: KnowledgePipelineRunDetail): Promise<void> => {
  if (!confirm(`确认取消运行 ${run.id}？`)) return
  try {
    await cancelKnowledgePipelineRun(knowledgeId.value, run.id)
    await load()
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '取消运行失败'
  }
}
const retryRun = async (run: KnowledgePipelineRunDetail): Promise<void> => {
  try {
    await retryKnowledgePipelineRun(knowledgeId.value, run.id)
    await load()
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '重试运行失败'
  }
}
const load = async (): Promise<void> => {
  loading.value = true
  error.value = ''
  try {
    if (!projectStore.loaded) await projectStore.loadProjects()
    await store.load(projectStore.currentProject?.id)
    runs.value = await getKnowledgePipelineRuns(knowledgeId.value)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '运行记录加载失败'
  } finally {
    loading.value = false
  }
}
onMounted(() => void load())
</script>

<template>
  <AppLayout>
    <div class="knowledge-runs-page">
      <header class="runs-header">
        <div>
          <button class="back" type="button" @click="router.push(`/knowledge/${knowledgeId}/pipeline`)">← 返回 Pipeline</button>
          <h1>{{ selected?.name ?? '知识库' }} · 运行记录</h1>
          <p>每次构建都保留流程版本、节点阶段、进度和错误信息；浏览器关闭后可从这里恢复。</p>
        </div>
        <button class="refresh" type="button" :disabled="loading" @click="load">{{ loading ? '刷新中…' : '刷新' }}</button>
      </header>
      <div v-if="error" class="error">{{ error }}</div>
      <section class="runs-card">
        <div v-if="!loading && !runs.length" class="empty">暂无 Pipeline Run。上传文档或从处理流程页启动构建后，运行记录会出现在这里。</div>
        <article v-for="run in runs" :key="run.id" class="run-row">
          <div class="run-main">
            <strong>{{ run.id }}</strong
            ><span class="status" :class="run.status">{{ statusLabel[run.status] ?? run.status }}</span
            ><small>流程 {{ run.pipeline_version ?? 'v1' }} · 文档 {{ run.document_id ?? '批次' }}</small
            ><small v-if="run.task_id" class="task-id">Worker：{{ run.task_id }}</small>
          </div>
          <div class="run-stage">
            <span>{{ stageLabel[run.current_stage] ?? run.current_stage }}</span>
            <div class="progress"><i :style="{ width: `${Math.min(100, Math.max(0, run.progress))}%` }" /></div>
            <small>{{ Math.round(run.progress) }}%</small>
          </div>
          <div class="run-times">
            <span>开始：{{ formatTime(run.started_at) }}</span
            ><span>结束：{{ formatTime(run.completed_at) }}</span>
          </div>
          <div class="run-actions">
            <button v-if="run.status === 'queued'" type="button" @click="cancelRun(run)">取消</button
            ><button v-if="run.status === 'failed' || run.status === 'cancelled'" type="button" @click="retryRun(run)">重试</button>
          </div>
          <div v-if="run.error" class="run-error">{{ run.error }}</div>
          <details v-if="Object.keys(run.metrics ?? {}).length" class="run-metrics">
            <summary>节点指标</summary>
            <pre>{{ JSON.stringify(run.metrics, null, 2) }}</pre>
          </details>
        </article>
      </section>
    </div>
  </AppLayout>
</template>

<style scoped>
.knowledge-runs-page {
  min-height: calc(100vh - 64px);
  padding: 28px 32px;
  background: #f4f8fe;
  color: #1f314a;
}
.runs-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 20px;
  margin-bottom: 18px;
}
.runs-header h1 {
  margin: 8px 0 5px;
  font-size: 25px;
}
.runs-header p {
  margin: 0;
  color: #74869d;
  font-size: 13px;
}
.back,
.refresh {
  border: 1px solid #cad9eb;
  border-radius: 6px;
  padding: 8px 14px;
  background: #fff;
  color: #2675dd;
  cursor: pointer;
}
.refresh {
  background: #2675dd;
  border-color: #2675dd;
  color: #fff;
}
.refresh:disabled {
  opacity: 0.55;
}
.error {
  padding: 10px 14px;
  border-radius: 7px;
  background: #fff0f0;
  color: #bd3b45;
  margin-bottom: 12px;
}
.runs-card {
  background: #fff;
  border: 1px solid #d7e2ef;
  border-radius: 9px;
  overflow: hidden;
}
.empty {
  padding: 70px;
  text-align: center;
  color: #8395ab;
}
.run-row {
  display: grid;
  grid-template-columns: 1.4fr 1fr 1.2fr;
  gap: 22px;
  align-items: center;
  padding: 17px 20px;
  border-bottom: 1px solid #e7eef7;
}
.run-row:last-child {
  border-bottom: 0;
}
.run-main strong,
.run-main small,
.run-times span {
  display: block;
}
.run-main strong {
  font-family: monospace;
  font-size: 13px;
}
.run-main small,
.run-times {
  color: #8191a7;
  font-size: 12px;
  margin-top: 6px;
}
.task-id {
  font-family: monospace;
  color: #2675dd;
}
.status {
  display: inline-block;
  margin-left: 10px;
  border-radius: 10px;
  padding: 3px 8px;
  background: #edf2f8;
  color: #687d96;
  font-size: 11px;
}
.status.completed,
.status.ready {
  background: #e7f7ee;
  color: #228451;
}
.status.queued,
.status.running {
  background: #e8f2ff;
  color: #2675dd;
}
.status.waiting_review {
  background: #fff5df;
  color: #ac7417;
}
.status.failed {
  background: #fff0f0;
  color: #c13743;
}
.run-stage {
  display: grid;
  grid-template-columns: auto 1fr auto;
  gap: 9px;
  align-items: center;
  font-size: 12px;
}
.progress {
  height: 6px;
  background: #e8eef6;
  border-radius: 5px;
  overflow: hidden;
}
.progress i {
  display: block;
  height: 100%;
  background: #4d9bf0;
  border-radius: 5px;
}
.run-times {
  margin: 0;
  line-height: 1.7;
}
.run-error {
  grid-column: 1/-1;
  padding: 9px 11px;
  border-radius: 5px;
  background: #fff4f4;
  color: #b83b45;
  font-size: 12px;
}
.run-metrics {
  grid-column: 1/-1;
  color: #6d8099;
  font-size: 12px;
}
.run-metrics pre {
  margin: 8px 0 0;
  padding: 10px;
  background: #f6f9fc;
  overflow: auto;
}
@media (max-width: 900px) {
  .run-row {
    grid-template-columns: 1fr;
  }
  .run-error,
  .run-metrics {
    grid-column: auto;
  }
}
.run-actions {
  display: flex;
  gap: 8px;
  justify-content: flex-end;
}
.run-actions button {
  border: 1px solid #cad9eb;
  border-radius: 5px;
  padding: 5px 10px;
  background: #fff;
  color: #2675dd;
  cursor: pointer;
}
</style>
