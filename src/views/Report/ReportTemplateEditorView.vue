<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref } from 'vue'
import { ArrowLeftOutlined, SaveOutlined } from '@ant-design/icons-vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import type { JSONContent } from '@tiptap/core'
import type { Editor as TiptapEditor } from '@tiptap/vue-3'
import AppHeader from '@/components/layout/AppHeader.vue'
import StatusBar from '@/components/layout/StatusBar.vue'
import { isApiMode } from '@/api/client'
import type { ReportTemplateDefinitionPayload, ReportTemplateDetail } from '@/services/report.service'
import { useReportStore } from '@/stores/report'
import { useProjectStore } from '@/stores/project'

// Tiptap is only needed after entering the template editor. Keep the editor
// component and its extensions out of the report-list and app-shell chunks.
const EditorContent = defineAsyncComponent(() => import('@tiptap/vue-3').then(({ EditorContent: component }) => component))

const router = useRouter()
const route = useRoute()
const store = useReportStore()
const projectStore = useProjectStore()
const editor = ref<TiptapEditor>()
const dirty = ref(false)
const saving = ref(false)
const loading = ref(false)
const error = ref('')
const detail = ref<ReportTemplateDetail | null>(null)
const title = ref('区域地质调查报告模板')
const reportType = ref('project_summary')
const defaultChapterNames = ['前言', '自然地理与社会经济', '地质背景', '区域地质', '地层', '构造', '矿产地质', '结论与建议']
interface ChapterDraft {
  key: string
  title: string
  content: JSONContent | string
  prompt: string
  allowAi: boolean
  allowManual: boolean
  sourceIds: string[]
}
const defaultContent =
  '<h2>本章节</h2><p>本章节将根据当前项目数据和知识库内容自动生成。您可以在此编辑模板章节、生成提示与数据来源。</p><p><strong>章节目标：</strong>补充本章节的业务目标和输出要求。</p>'
const defaultContentFor = (title: string): string =>
  `<h2>${title}</h2><p>本章节将根据当前项目数据和知识库内容自动生成。您可以在此编辑模板章节、生成提示与数据来源。</p><p><strong>章节目标：</strong>补充“${title}”的业务目标和输出要求。</p>`
const makeDraft = (title: string, index: number, overrides: Partial<ChapterDraft> = {}): ChapterDraft => ({
  key: `section_${index + 1}`,
  title,
  content: defaultContentFor(title),
  prompt: `根据当前项目背景、数据来源与知识库生成正式报告${title}。`,
  allowAi: true,
  allowManual: true,
  sourceIds: ['当前项目'],
  ...overrides,
})
const chapterDrafts = ref<ChapterDraft[]>(defaultChapterNames.map((name, index) => makeDraft(name, index)))
const chapters = computed(() => chapterDrafts.value.map((chapter) => chapter.title))
const sectionKeys = computed(() => chapterDrafts.value.map((chapter) => chapter.key))
const activeChapter = ref(0)
const activeDraft = computed(() => chapterDrafts.value[activeChapter.value] ?? chapterDrafts.value[0])
const normalizeReturnPath = (value: unknown): string | null => {
  const path = Array.isArray(value) ? value[0] : value
  if (typeof path !== 'string') return null
  const pathname = path.split(/[?#]/u)[0]
  return pathname === '/reports' || pathname === '/reports/templates' ? path : null
}
const returnPath = computed(
  () =>
    normalizeReturnPath(route.query.returnTo) ??
    normalizeReturnPath(typeof window === 'undefined' ? null : window.history.state?.back) ??
    '/reports',
)
const returnLabel = computed(() => (returnPath.value.startsWith('/reports/templates') ? '报告模板管理' : '报告中心'))
const chapterTitle = computed({
  get: () => activeDraft.value?.title ?? '',
  set: (value: string) => {
    if (activeDraft.value) {
      activeDraft.value.title = value
      dirty.value = true
    }
  },
})
const prompt = computed({
  get: () => activeDraft.value?.prompt ?? '',
  set: (value: string) => {
    if (activeDraft.value) {
      activeDraft.value.prompt = value
      dirty.value = true
    }
  },
})
const allowAi = computed({
  get: () => activeDraft.value?.allowAi ?? true,
  set: (value: boolean) => {
    if (activeDraft.value) {
      activeDraft.value.allowAi = value
      dirty.value = true
    }
  },
})
const allowManual = computed({
  get: () => activeDraft.value?.allowManual ?? true,
  set: (value: boolean) => {
    if (activeDraft.value) {
      activeDraft.value.allowManual = value
      dirty.value = true
    }
  },
})
const sourceIds = computed({
  get: () => activeDraft.value?.sourceIds ?? [],
  set: (value: string[]) => {
    if (activeDraft.value) {
      activeDraft.value.sourceIds = value
      dirty.value = true
    }
  },
})
const templateId = computed(() => (typeof route.params.templateId === 'string' ? route.params.templateId : ''))
const hasSavedVersion = computed(() => Boolean(templateId.value || detail.value))
const createEditor = async (content: JSONContent | string = activeDraft.value?.content ?? defaultContent): Promise<void> => {
  const [{ Editor }, { default: StarterKit }] = await Promise.all([import('@tiptap/vue-3'), import('@tiptap/starter-kit')])
  editor.value = new Editor({
    extensions: [StarterKit],
    content,
    onUpdate: () => {
      dirty.value = true
    },
  })
}
const applyDetail = (value: ReportTemplateDetail): void => {
  detail.value = value
  title.value = value.template.name
  reportType.value = value.template.reportType
  const sections = value.version.definition.section_schema ?? []
  const sectionRows: Array<Record<string, unknown>> = sections.length
    ? sections
    : defaultChapterNames.map((title, index) => ({ title, section_key: `section_${index + 1}` }))
  const fixedParagraphs = Array.isArray(value.version.definition.fixed_paragraphs) ? value.version.definition.fixed_paragraphs : []
  const styleSnapshot = value.version.styleSnapshot ?? {}
  const chapterSettings = (styleSnapshot.chapters ?? {}) as Record<string, Partial<ChapterDraft>>
  chapterDrafts.value = sectionRows.map((item, index) => {
    const key = String(item.section_key ?? `section_${index + 1}`)
    const fixed = fixedParagraphs.find((paragraph) => String(paragraph.section_key ?? '') === key)
    const settings = chapterSettings[key] ?? {}
    return makeDraft(String(item.title ?? key ?? '未命名章节'), index, {
      key,
      content: (fixed?.content as JSONContent | string | undefined) ?? defaultContentFor(String(item.title ?? key)),
      prompt: String(item.instruction ?? settings.prompt ?? ''),
      allowAi: item.generation_mode !== 'manual',
      allowManual: settings.allowManual !== false,
      sourceIds: Array.isArray(item.required_sources) ? item.required_sources.map(String) : ['当前项目'],
    })
  })
  activeChapter.value = 0
}
onMounted(async () => {
  loading.value = true
  try {
    if (!projectStore.loaded) await projectStore.loadProjects()
    if (templateId.value && isApiMode()) {
      const loaded = await store.loadTemplate(templateId.value)
      const currentProjectId = projectStore.currentProject?.id
      if (loaded.template.projectId && loaded.template.projectId !== currentProjectId) {
        throw new Error('模板不属于当前项目，已阻止加载')
      }
      applyDetail(loaded)
    }
    await createEditor(activeDraft.value?.content ?? defaultContent)
    dirty.value = false
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '模板详情加载失败'
    await createEditor(activeDraft.value?.content ?? defaultContent)
    dirty.value = false
  } finally {
    loading.value = false
  }
})
onBeforeUnmount(() => editor.value?.destroy())
const persistActiveChapter = (): void => {
  if (editor.value && activeDraft.value) activeDraft.value.content = editor.value.getJSON()
}
const beforeUnload = (event: BeforeUnloadEvent): void => {
  if (dirty.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}
onMounted(() => window.addEventListener('beforeunload', beforeUnload))
onBeforeUnmount(() => window.removeEventListener('beforeunload', beforeUnload))
onBeforeRouteLeave(() => {
  if (!dirty.value || window.confirm('模板存在未保存修改，确定离开吗？')) return true
  return false
})
const goBack = (): void => {
  const historyReturnPath = normalizeReturnPath(typeof window === 'undefined' ? null : window.history.state?.back)
  if (historyReturnPath === returnPath.value) {
    router.back()
    return
  }
  void router.push(returnPath.value)
}
const buildDefinition = (): ReportTemplateDefinitionPayload => ({
  template_id: templateId.value || 'new_template',
  version: (detail.value?.template.currentVersion ?? 0) + 1,
  report_type: reportType.value,
  section_schema: chapterDrafts.value.map((chapter, index) => ({
    section_key: chapter.key || `section_${index + 1}`,
    title: chapter.title,
    level: 1,
    order_index: index,
    generation_mode: chapter.allowAi ? 'generated' : 'manual',
    depends_on: [],
    instruction: chapter.prompt,
    required_sources: chapter.sourceIds,
    required_artifacts: [],
    required_tables: [],
  })),
  fixed_paragraphs: chapterDrafts.value.map((chapter) => ({ section_key: chapter.key, content: chapter.content })),
})
const save = async (): Promise<void> => {
  if (!isApiMode()) {
    persistActiveChapter()
    localStorage.setItem('qcopilot-report-template-draft', JSON.stringify({ title: title.value, chapters: chapterDrafts.value }))
    dirty.value = false
    return
  }
  saving.value = true
  error.value = ''
  try {
    persistActiveChapter()
    const definition = buildDefinition()
    const styleSnapshot = {
      chapters: Object.fromEntries(
        chapterDrafts.value.map((chapter) => [chapter.key, { prompt: chapter.prompt, allowManual: chapter.allowManual }]),
      ),
    }
    const result = detail.value
      ? await store.updateTemplate(templateId.value, { name: title.value, definition, styleSnapshot })
      : await store.createTemplate({
          name: title.value,
          reportType: reportType.value,
          projectId: projectStore.currentProject?.id,
          definition,
          styleSnapshot,
        })
    applyDetail(result)
    editor.value?.destroy()
    await createEditor(activeDraft.value?.content ?? defaultContent)
    dirty.value = false
    if (!templateId.value) {
      await router.replace({ path: `/reports/templates/${result.template.id}/edit`, query: { returnTo: returnPath.value } })
    }
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '模板保存失败'
  } finally {
    saving.value = false
  }
}
const addChapter = async (): Promise<void> => {
  persistActiveChapter()
  const name = `新章节 ${chapterDrafts.value.length + 1}`
  chapterDrafts.value.push(makeDraft(name, chapterDrafts.value.length, { key: `section_${Date.now()}` }))
  activeChapter.value = chapterDrafts.value.length - 1
  editor.value?.destroy()
  await createEditor(activeDraft.value?.content ?? defaultContent)
  dirty.value = true
}
const selectChapter = async (index: number): Promise<void> => {
  if (index === activeChapter.value) return
  persistActiveChapter()
  activeChapter.value = index
  editor.value?.destroy()
  await createEditor(activeDraft.value?.content ?? defaultContent)
}
const updateChapterTitle = (value: string): void => {
  chapterTitle.value = value
}
</script>

<template>
  <div class="template-editor">
    <AppHeader />
    <div class="editor-top">
      <button type="button" @click="goBack"><ArrowLeftOutlined />{{ returnLabel }}</button
      ><a-input v-model:value="title" @update:value="dirty = true" /><span>{{
        loading ? '正在加载' : dirty ? '未保存修改' : hasSavedVersion ? '服务端版本已保存' : '尚未保存'
      }}</span
      ><a-button type="primary" :loading="saving" @click="save"><SaveOutlined />保存模板版本</a-button>
    </div>
    <div v-if="error" class="editor-error">{{ error }}</div>
    <div class="template-body">
      <aside class="chapter-tree">
        <h3>章节目录</h3>
        <button
          v-for="(chapter, index) in chapters"
          :key="sectionKeys[index]"
          type="button"
          :class="{ active: index === activeChapter }"
          @click="selectChapter(index)"
        >
          <span>{{ index + 1 }}</span
          >{{ chapter }}</button
        ><a-button block @click="addChapter">＋ 添加章节</a-button>
      </aside>
      <section class="editor-area">
        <div class="editor-toolbar">
          <button type="button" @click="editor?.chain().focus().toggleBold().run()"><b>B</b></button
          ><button type="button" @click="editor?.chain().focus().toggleItalic().run()"><i>I</i></button
          ><button type="button" @click="editor?.chain().focus().toggleBulletList().run()">• 列表</button
          ><button type="button" @click="editor?.chain().focus().toggleHeading({ level: 2 }).run()">标题</button>
        </div>
        <EditorContent v-if="editor" :editor="editor" />
      </section>
      <aside class="chapter-config">
        <h3>章节配置</h3>
        <label>章节标题<a-input v-model:value="chapterTitle" @change="updateChapterTitle(chapterTitle)" /></label
        ><label class="check"><a-checkbox v-model:checked="allowAi">允许 AI 生成</a-checkbox></label
        ><label>生成 Prompt<a-textarea v-model:value="prompt" :rows="5" /></label
        ><label
          >数据来源<a-select
            v-model:value="sourceIds"
            mode="multiple"
            :options="[
              { label: '当前项目', value: '当前项目' },
              { label: '项目知识库', value: '项目知识库' },
              { label: '分析结果图层', value: '分析结果图层' },
            ]" /></label
        ><label class="check"><a-checkbox v-model:checked="allowManual">允许人工编辑</a-checkbox></label>
        <p class="editor-notice">模板章节、版本和生成策略保存到 PostgreSQL；重新生成时使用当前服务端版本。</p>
      </aside>
    </div>
    <StatusBar />
  </div>
</template>

<style scoped lang="scss">
.template-editor {
  width: 100%;
  height: 100%;
  background: var(--q-bg-canvas);
}
.editor-top {
  display: flex;
  height: 51px;
  align-items: center;
  gap: 13px;
  padding: 0 18px;
  border-bottom: 1px solid var(--q-border);
  background: var(--q-bg-surface);
}
.editor-top button {
  border: 0;
  color: var(--q-text-secondary);
  background: transparent;
  cursor: pointer;
}
.editor-top .ant-input {
  width: 320px;
  font-size: 14px;
}
.editor-top > span {
  color: var(--q-text-subtle);
  font-size: var(--q-meta-size);
}
.editor-top .ant-btn {
  margin-left: auto;
}
.template-body {
  display: grid;
  height: calc(100% - var(--q-header-height) - 51px - var(--q-status-height));
  grid-template-columns: 230px minmax(500px, 1fr) 280px;
}
.chapter-tree,
.chapter-config {
  padding: 17px 14px;
  border-right: 1px solid var(--q-border);
  background: var(--q-bg-surface);
}
.chapter-config {
  border-right: 0;
  border-left: 1px solid var(--q-border);
}
.chapter-tree h3,
.chapter-config h3 {
  margin: 0 0 17px;
  color: var(--q-text-primary);
  font-size: 14px;
}
.chapter-tree button {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 8px;
  margin-bottom: 4px;
  padding: 10px;
  border: 0;
  border-radius: 5px;
  color: var(--q-text-secondary);
  background: transparent;
  text-align: left;
  cursor: pointer;
}
.chapter-tree button.active,
.chapter-tree button:hover {
  color: var(--q-text-on-primary);
  background: var(--q-sidebar-item-active);
}
.chapter-tree button span {
  display: grid;
  width: 21px;
  height: 21px;
  place-items: center;
  border-radius: 50%;
  color: var(--q-primary-hover);
  background: var(--q-sidebar-item-active);
  font-size: var(--q-meta-size);
}
.chapter-tree .ant-btn {
  margin-top: 15px;
}
.editor-area {
  min-width: 0;
  padding: 18px 8vw;
  overflow: auto;
  background: var(--q-bg-surface-raised);
}
.editor-toolbar {
  display: flex;
  gap: 8px;
  margin: -3px 0 18px;
}
.editor-toolbar button {
  min-width: 34px;
  padding: 5px 8px;
  border: 1px solid var(--q-control-border);
  border-radius: 4px;
  color: var(--q-text-secondary);
  background: var(--q-bg-surface);
  cursor: pointer;
}
.editor-area :deep(.tiptap) {
  min-height: 420px;
  padding: 30px 40px;
  outline: none;
  color: var(--q-text-body);
  background: var(--q-bg-surface);
  box-shadow: var(--q-shadow-sm);
  line-height: 1.8;
}
.editor-area :deep(.tiptap h2) {
  color: var(--q-text-primary);
}
.chapter-config label {
  display: block;
  margin-bottom: 15px;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.chapter-config label .ant-input,
.chapter-config label .ant-select,
.chapter-config label .ant-input-affix-wrapper {
  display: block;
  width: 100%;
  margin-top: 6px;
}
.chapter-config .check {
  display: flex;
  align-items: center;
  gap: 5px;
}
</style>
