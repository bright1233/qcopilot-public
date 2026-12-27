<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeftOutlined, CheckOutlined, FileTextOutlined, InboxOutlined, LinkOutlined } from '@ant-design/icons-vue'
import AppLayout from '@/layouts/AppLayout.vue'
import {
  createKnowledgeBase,
  updateKnowledgeBase,
  uploadKnowledgeDocument,
  uploadKnowledgeUrl,
  waitForKnowledgePipelineRun,
} from '@/services/knowledge.service'
import { useProjectStore } from '@/stores/project'

const router = useRouter()
const route = useRoute()
const projectStore = useProjectStore()
const step = ref(0)
const name = ref('')
const description = ref('')
const source = ref<'file' | 'text' | 'web'>('file')
const textContent = ref('')
const webUrl = ref('')
const file = ref<File | null>(null)
const createdId = ref('')
const createdDocumentId = ref('')
const reviewConfirmed = ref(false)
const saving = ref(false)
const savingPhase = ref('')
const error = ref('')
const fileInput = ref<HTMLInputElement>()

const stepLabels = ['基础信息', '添加内容', '分块审阅', '分段与索引', '完成']
const canContinue = computed(() =>
  step.value === 0
    ? Boolean(name.value.trim())
    : step.value === 1
      ? source.value === 'file'
        ? Boolean(file.value)
        : source.value === 'text'
          ? Boolean(textContent.value.trim())
          : /^https?:\/\/\S+$/u.test(webUrl.value.trim())
      : step.value === 2
        ? reviewConfirmed.value
        : true,
)
const continueLabel = computed(() => {
  if (saving.value) return savingPhase.value || '处理中…'
  return step.value === 4 ? '进入知识库' : '继续'
})

onMounted(async () => {
  if (!projectStore.loaded) await projectStore.loadProjects()
  const datasetId = String(route.query.datasetId ?? '')
  const documentId = String(route.query.documentId ?? '')
  if (datasetId && documentId && route.query.reviewed === '1') {
    createdId.value = datasetId
    createdDocumentId.value = documentId
    reviewConfirmed.value = true
    step.value = 3
  }
})

const chooseFile = (): void => fileInput.value?.click()
const onFileChange = (event: Event): void => {
  file.value = (event.target as HTMLInputElement).files?.[0] ?? null
  error.value = ''
}

const formatCreateError = (reason: unknown): string => {
  const message = reason instanceof Error ? reason.message : '知识库创建失败'
  if (/timeout|ECONNABORTED|超时/iu.test(message)) {
    return createdId.value
      ? '文档处理时间超过预期。知识库已保留，可点击“继续”安全重试，不会重复创建知识库。'
      : '创建请求超时，请确认后端服务正常后重试。'
  }
  return message
}

const next = async (): Promise<void> => {
  if (!canContinue.value) return
  error.value = ''
  if (step.value === 0) {
    step.value = 1
    return
  }
  if (step.value === 1) {
    if (!projectStore.currentProject?.id) {
      error.value = '请先选择当前项目'
      return
    }
    saving.value = true
    try {
      let datasetId = createdId.value
      if (!datasetId) {
        savingPhase.value = '正在创建知识库…'
        const dataset = await createKnowledgeBase({
          name: name.value.trim(),
          description: description.value.trim(),
          project_id: projectStore.currentProject.id,
          provider: 'internal',
          permission: 'only_me',
          indexing_technique: 'high_quality',
          doc_form: 'text_model',
          data_source_type: source.value,
        })
        datasetId = dataset.id
        createdId.value = datasetId
      }
      savingPhase.value = source.value === 'web' ? '正在抓取并分块…' : '正在解析并分块…'
      let result: Awaited<ReturnType<typeof uploadKnowledgeDocument>> = null
      if (source.value === 'file' && file.value)
        result = await uploadKnowledgeDocument(datasetId, file.value, { reviewBeforeIndex: true, asyncIngest: true })
      if (source.value === 'text' && textContent.value.trim()) {
        const blob = new File([textContent.value], `${name.value.trim()}.txt`, { type: 'text/plain' })
        result = await uploadKnowledgeDocument(datasetId, blob, { reviewBeforeIndex: true, asyncIngest: true })
      }
      if (source.value === 'web')
        result = await uploadKnowledgeUrl(datasetId, webUrl.value.trim(), name.value.trim(), {
          reviewBeforeIndex: true,
          asyncIngest: true,
        })
      const finished = result?.pipeline_run_id ? await waitForKnowledgePipelineRun(datasetId, result.pipeline_run_id) : null
      if (finished?.status === 'failed' || finished?.status === 'cancelled') {
        throw new Error(finished.error || '文档处理失败，请在运行记录中重试')
      }
      if (finished?.document_id) createdDocumentId.value = finished.document_id
      else if (result?.document_id) createdDocumentId.value = result.document_id
      step.value = 2
    } catch (reason) {
      error.value = formatCreateError(reason)
    } finally {
      saving.value = false
      savingPhase.value = ''
    }
    return
  }
  if (step.value === 2) {
    if (!createdId.value || !createdDocumentId.value) {
      error.value = '分块结果尚未生成，请返回上一步重试'
      return
    }
    void router.push(
      `/knowledge/${createdId.value}/documents/${createdDocumentId.value}/chunks/review?returnTo=/knowledge/create&datasetId=${createdId.value}&documentId=${createdDocumentId.value}`,
    )
    return
  }
  if (step.value === 3) {
    if (createdId.value) {
      saving.value = true
      savingPhase.value = '正在保存索引配置…'
      try {
        await updateKnowledgeBase(createdId.value, {
          indexing_technique: 'high_quality',
          doc_form: 'text_model',
          chunk_config: { strategy: 'automatic', size: 512, overlap: 50 },
        })
        step.value = 4
      } catch (reason) {
        error.value = reason instanceof Error ? reason.message : '索引配置保存失败'
      } finally {
        saving.value = false
        savingPhase.value = ''
      }
    }
    return
  }
  void router.push(`/knowledge/${createdId.value}/documents`)
}
</script>

<template>
  <AppLayout>
    <div class="dify-create-page">
      <div class="dify-create-shell">
        <button class="dify-back" type="button" @click="router.push('/knowledge')"><ArrowLeftOutlined />返回知识库</button>
        <header class="dify-create-header">
          <h1>创建知识库</h1>
          <p>按照步骤配置一个可被应用和工作流检索的知识库。</p>
        </header>
        <nav class="dify-stepper">
          <div v-for="(label, index) in stepLabels" :key="label" class="dify-step" :class="{ active: index === step, done: index < step }">
            <span>{{ index < step ? '✓' : index + 1 }}</span
            ><strong>{{ label }}</strong>
          </div>
        </nav>
        <div v-if="error" class="dify-alert">{{ error }}</div>

        <section v-if="step === 0" class="dify-form-card">
          <h2>基础信息</h2>
          <p class="dify-help">先为知识库设置一个清晰的名称和描述。</p>
          <label>知识库名称<input v-model="name" maxlength="255" placeholder="例如：地质勘查报告" /></label>
          <label>描述<textarea v-model="description" rows="4" placeholder="描述知识库包含的内容和用途" /></label>
        </section>
        <section v-else-if="step === 1" class="dify-form-card">
          <h2>添加内容</h2>
          <p class="dify-help">选择一种数据源。后续可继续向知识库添加文档。</p>
          <div class="dify-source-grid">
            <button type="button" :class="{ selected: source === 'file' }" :disabled="saving" @click="source = 'file'">
              <FileTextOutlined /><strong>本地文件</strong><small>PDF、DOCX、TXT、Markdown</small>
            </button>
            <button type="button" :class="{ selected: source === 'text' }" :disabled="saving" @click="source = 'text'">
              <InboxOutlined /><strong>输入文本</strong><small>直接粘贴或编辑文本内容</small>
            </button>
            <button type="button" :class="{ selected: source === 'web' }" :disabled="saving" @click="source = 'web'">
              <LinkOutlined /><strong>网页内容</strong><small>抓取公开网页并建立索引</small>
            </button>
          </div>
          <div v-if="source === 'file'" class="dify-upload" :class="{ disabled: saving }" @click="!saving && chooseFile()">
            <input ref="fileInput" type="file" hidden :disabled="saving" @change="onFileChange" /><FileTextOutlined /><strong>{{
              file?.name || '点击选择文件'
            }}</strong
            ><small>{{ file ? `${Math.ceil(file.size / 1024)} KB` : '支持拖拽上传' }}</small>
          </div>
          <textarea
            v-else-if="source === 'text'"
            v-model="textContent"
            class="dify-textarea"
            rows="10"
            placeholder="输入需要加入知识库的内容"
          />
          <div v-else>
            <input v-model="webUrl" class="dify-web-url" type="url" placeholder="https://example.com/geology-report" />
            <p class="dify-source-tip">仅支持公开 HTTP(S) 地址，系统会抓取页面并进入同一套解析、分段和索引流程。</p>
          </div>
          <div v-if="saving" class="dify-processing" role="status" aria-live="polite">
            <span class="dify-spinner" />
            <div>
              <strong>{{ savingPhase }}</strong>
              <small>大文件需要完成解析和分块，请勿重复提交或关闭页面。</small>
            </div>
          </div>
        </section>
        <section v-else-if="step === 2" class="dify-form-card">
          <h2>分块审阅</h2>
          <p class="dify-help">文档已完成解析和分块，向量化尚未开始。请先查看并修订分块结果。</p>
          <div class="dify-option-row">
            <div><strong>分块结果</strong><small>可编辑正文、标题路径、关键词和地矿元数据</small></div>
            <b>待审阅</b>
          </div>
          <button class="dify-primary-button" type="button" @click="next">打开分块审阅</button>
        </section>
        <section v-else-if="step === 3" class="dify-form-card">
          <h2>分段与索引</h2>
          <p class="dify-help">确认分块后再保存索引配置并继续构建。</p>
          <div class="dify-option-row">
            <div><strong>索引方式</strong><small>适合需要更高召回质量的地矿文档</small></div>
            <b>高质量</b>
          </div>
          <div class="dify-option-row">
            <div><strong>分段方式</strong><small>按文档结构自动识别标题和段落</small></div>
            <b>自动分段</b>
          </div>
          <div class="dify-option-row">
            <div><strong>Embedding 模型</strong><small>由系统模型配置提供</small></div>
            <b>text-embedding-v4</b>
          </div>
        </section>
        <section v-else class="dify-finished">
          <div class="dify-success-icon"><CheckOutlined /></div>
          <h2>知识库创建成功</h2>
          <p>文档正在进入索引流程，你可以进入文档列表查看处理状态。</p>
          <button class="dify-primary-button" type="button" @click="router.push(`/knowledge/${createdId}/documents`)">进入知识库</button>
        </section>

        <footer class="dify-create-footer">
          <button v-if="step > 0 && step < 4" class="dify-secondary-button" type="button" :disabled="saving" @click="step -= 1">
            上一步</button
          ><span /><button class="dify-primary-button" type="button" :disabled="!canContinue || saving" @click="next">
            {{ continueLabel }}
          </button>
        </footer>
      </div>
    </div>
  </AppLayout>
</template>

<style scoped lang="scss">
.dify-create-page {
  height: 100%;
  overflow: auto;
  padding: 24px 0 48px;
  color: var(--q-kb-text);
  background: var(--q-kb-page);
}
.dify-create-shell {
  width: min(1280px, calc(100% - 64px));
  margin: 0 auto;
}
.dify-back {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 0;
  border: 0;
  color: var(--q-kb-text-secondary);
  background: transparent;
  font-size: 12px;
  cursor: pointer;
}
.dify-create-header {
  margin: 24px 0 24px;
}
h1 {
  margin: 0 0 8px;
  color: var(--q-kb-heading);
  font-size: 26px;
  font-weight: 600;
}
.dify-create-header p,
.dify-help {
  margin: 0;
  color: var(--q-kb-text-secondary);
  font-size: 13px;
}
.dify-stepper {
  display: flex;
  margin-bottom: 24px;
}
.dify-step {
  display: flex;
  flex: 1;
  align-items: center;
  gap: 8px;
  color: var(--q-kb-text-muted);
  font-size: 12px;
}
.dify-step:not(:last-child)::after {
  flex: 1;
  height: 1px;
  margin: 0 14px;
  background: var(--q-kb-border);
  content: '';
}
.dify-step span {
  display: grid;
  width: 24px;
  height: 24px;
  flex: 0 0 24px;
  place-items: center;
  border: 1px solid var(--q-kb-border-strong);
  border-radius: 50%;
  background: var(--q-kb-surface);
  font-size: var(--q-meta-size);
}
.dify-step.active {
  color: var(--q-kb-primary);
}
.dify-step.active span,
.dify-step.done span {
  border-color: var(--q-kb-primary);
  color: var(--q-kb-on-primary);
  background: var(--q-kb-primary);
}
.dify-step.done {
  color: var(--q-kb-text);
}
.dify-form-card {
  min-height: clamp(390px, 52vh, 520px);
  padding: 30px;
  border: 1px solid var(--q-kb-border);
  border-radius: 10px;
  background: var(--q-kb-surface);
  box-shadow: 0 1px 2px var(--q-kb-shadow-color);
}
.dify-form-card h2,
.dify-finished h2 {
  margin: 0 0 8px;
  color: var(--q-kb-heading);
  font-size: 17px;
}
label {
  display: block;
  margin-top: 24px;
  color: var(--q-kb-text);
  font-size: 12px;
  font-weight: 500;
}
input,
textarea {
  display: block;
  width: 100%;
  margin-top: 8px;
  padding: 10px 12px;
  border: 1px solid var(--q-kb-border-strong);
  border-radius: 6px;
  outline: 0;
  color: var(--q-kb-text);
  background: var(--q-kb-surface);
  font-size: 13px;
  resize: vertical;
}
input:focus,
textarea:focus {
  border-color: var(--q-kb-focus);
  box-shadow: 0 0 0 3px var(--q-kb-primary-soft);
}
.dify-source-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
  margin-top: 24px;
}
.dify-source-grid button {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  min-height: 112px;
  flex-direction: column;
  padding: 16px;
  border: 1px solid var(--q-kb-border);
  border-radius: 7px;
  color: var(--q-kb-text);
  background: var(--q-kb-surface);
  text-align: left;
  cursor: pointer;
  transition:
    border-color 0.18s ease,
    background-color 0.18s ease,
    box-shadow 0.18s ease;
}
.dify-source-grid button:hover {
  border-color: var(--q-kb-border-strong);
  background: var(--q-kb-primary-soft);
}
.dify-source-grid button:disabled {
  cursor: not-allowed;
  opacity: 0.72;
}
.dify-source-grid button.selected {
  border-color: var(--q-kb-focus);
  box-shadow: 0 0 0 3px var(--q-kb-primary-soft);
}
.dify-source-grid button > span,
.dify-source-grid button > svg {
  color: var(--q-kb-primary);
  font-size: 18px;
}
.dify-source-grid small,
.dify-upload small,
.dify-option-row small {
  color: var(--q-kb-text-muted);
  font-size: var(--q-meta-size);
  font-weight: 400;
}
.dify-upload {
  display: flex;
  align-items: center;
  min-height: 150px;
  gap: 8px;
  flex-direction: column;
  justify-content: center;
  margin-top: 18px;
  border: 1px dashed var(--q-kb-border-strong);
  border-radius: 7px;
  color: var(--q-kb-text-secondary);
  background: var(--q-kb-surface-soft);
  cursor: pointer;
  transition:
    border-color 0.18s ease,
    background-color 0.18s ease;
}
.dify-upload:hover {
  border-color: var(--q-kb-focus);
  background: var(--q-kb-primary-soft);
}
.dify-upload.disabled {
  cursor: not-allowed;
  opacity: 0.72;
}
.dify-upload .anticon {
  color: var(--q-kb-primary);
  font-size: 24px;
}
.dify-textarea {
  margin-top: 20px;
}
.dify-web-url {
  margin-top: 20px;
}
.dify-source-tip {
  margin: 8px 0 0;
  color: var(--q-kb-text-muted);
  font-size: var(--q-meta-size);
  line-height: 1.6;
}
.dify-processing {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 16px;
  padding: 12px 14px;
  border: 1px solid var(--q-kb-border);
  border-radius: 7px;
  color: var(--q-kb-text);
  background: var(--q-kb-primary-soft);
}
.dify-processing > div {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.dify-processing strong {
  font-size: 13px;
  font-weight: 500;
}
.dify-processing small {
  color: var(--q-kb-text-secondary);
  font-size: var(--q-meta-size);
}
.dify-spinner {
  width: 18px;
  height: 18px;
  flex: 0 0 18px;
  border: 2px solid var(--q-kb-border-strong);
  border-top-color: var(--q-kb-primary);
  border-radius: 50%;
  animation: dify-spin 0.8s linear infinite;
}
@keyframes dify-spin {
  to {
    transform: rotate(360deg);
  }
}
.dify-disabled-source {
  margin-top: 18px;
  padding: 16px;
  border-radius: 6px;
  color: var(--q-kb-text-secondary);
  background: var(--q-kb-surface-subtle);
  font-size: 12px;
}
.dify-option-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-top: 12px;
  padding: 15px;
  border: 1px solid var(--q-kb-border);
  border-radius: 6px;
}
.dify-option-row div {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.dify-option-row b {
  color: var(--q-kb-primary);
  font-size: 12px;
  font-weight: 500;
}
.dify-create-footer {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 18px;
}
.dify-create-footer span {
  flex: 1;
}
.dify-primary-button,
.dify-secondary-button {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-height: 36px;
  padding: 0 14px;
  border-radius: 6px;
  font-size: 13px;
  cursor: pointer;
}
.dify-secondary-button:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}
.dify-primary-button {
  border: 1px solid var(--q-kb-primary);
  color: var(--q-kb-on-primary);
  background: var(--q-kb-primary);
}
.dify-primary-button:disabled {
  border-color: var(--q-kb-border-strong);
  color: var(--q-kb-text-muted);
  background: var(--q-kb-border);
  cursor: not-allowed;
}
.dify-secondary-button {
  border: 1px solid var(--q-kb-border-strong);
  color: var(--q-kb-text);
  background: var(--q-kb-surface);
}
.dify-alert {
  margin-bottom: 14px;
  padding: 10px 12px;
  border: 1px solid var(--q-kb-error-border);
  border-radius: 6px;
  color: var(--q-kb-error);
  background: var(--q-kb-error-bg);
  font-size: 12px;
}
.dify-finished {
  padding: 70px 24px;
  border: 1px solid var(--q-kb-border);
  border-radius: 10px;
  background: var(--q-kb-surface);
  text-align: center;
}
.dify-success-icon {
  display: grid;
  width: 48px;
  height: 48px;
  margin: 0 auto 18px;
  place-items: center;
  border-radius: 50%;
  color: var(--q-kb-on-primary);
  background: var(--q-kb-success);
  font-size: 22px;
}
.dify-finished p {
  margin: 0 0 22px;
  color: var(--q-kb-text-secondary);
  font-size: 13px;
}
@media (max-width: 680px) {
  .dify-create-page {
    padding: 24px 16px 40px;
  }
  .dify-create-shell {
    width: 100%;
  }
  .dify-form-card {
    min-height: 0;
    padding: 22px;
  }
  .dify-source-grid {
    grid-template-columns: 1fr;
  }
  .dify-step strong {
    display: none;
  }
  .dify-step:not(:last-child)::after {
    margin: 0 7px;
  }
}
</style>
