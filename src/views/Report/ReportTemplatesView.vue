<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { CopyOutlined, DeleteOutlined, EditOutlined, PlusOutlined, SearchOutlined } from '@ant-design/icons-vue'
import { RouterLink, useRoute } from 'vue-router'
import AppLayout from '@/layouts/AppLayout.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useReportStore } from '@/stores/report'
import { useProjectStore } from '@/stores/project'

const store = useReportStore()
const projectStore = useProjectStore()
const route = useRoute()
const search = ref('')
const type = ref('全部类型')
const templates = computed(() =>
  store.templates.filter((item) => item.name.includes(search.value) && (type.value === '全部类型' || item.type === type.value)),
)
const templateEditorLocation = (path: string) => ({ path, query: { returnTo: route.fullPath } })
const copy = async (templateId: string): Promise<void> => {
  try {
    await store.copyTemplate(templateId)
  } catch (error) {
    store.error = error instanceof Error ? error.message : '模板复制失败'
  }
}
const archive = async (templateId: string): Promise<void> => {
  if (!window.confirm('确定归档这个报告模板吗？归档后不会删除已有报告。')) return
  try {
    await store.archiveTemplate(templateId)
  } catch (error) {
    store.error = error instanceof Error ? error.message : '模板归档失败'
  }
}
onMounted(async () => {
  if (!projectStore.loaded) await projectStore.loadProjects()
  await store.load(projectStore.currentProject?.id)
})
watch(
  () => projectStore.currentProject?.id,
  (projectId, previousProjectId) => {
    if (projectId && projectId !== previousProjectId) void store.load(projectId)
  },
)
</script>

<template>
  <AppLayout
    ><div class="templates-page">
      <PageHeader
        eyebrow="REPORT TEMPLATES / 05"
        title="报告模板管理"
        description="查看服务端报告模板，并进入编辑器配置章节与 AI 生成策略。"
        ><RouterLink :to="templateEditorLocation('/reports/templates/create')"
          ><a-button type="primary"><PlusOutlined />新建模板</a-button></RouterLink
        ></PageHeader
      >
      <div class="template-toolbar">
        <a-input v-model:value="search" placeholder="搜索模板名称、关键词..." size="large"
          ><template #prefix><SearchOutlined /></template></a-input
        ><a-select
          v-model:value="type"
          :options="['全部类型', '区域调查', '资源评估', '工程地质'].map((value) => ({ label: value, value }))"
          size="large"
        /><span>共 {{ templates.length }} 个模板</span>
      </div>
      <a-alert v-if="store.error" type="error" :message="store.error" show-icon closable @close="store.error = ''" />
      <div class="template-table panel">
        <table v-if="templates.length">
          <thead>
            <tr>
              <th>模板名称</th>
              <th>报告类型</th>
              <th>章节数</th>
              <th>更新时间</th>
              <th>创建人</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="template in templates" :key="template.id">
              <td>
                <div class="template-name">
                  <span :style="{ background: `${template.color}28`, color: template.color }">▤</span><strong>{{ template.name }}</strong>
                </div>
              </td>
              <td>{{ template.type }}</td>
              <td>{{ template.chapters }} 章</td>
              <td>{{ template.updatedAt }}</td>
              <td>{{ template.creator }}</td>
              <td><StatusTag :value="template.status" /></td>
              <td>
                <RouterLink :to="templateEditorLocation(`/reports/templates/${template.id}/edit`)"
                  ><a-button size="small"><EditOutlined />编辑</a-button></RouterLink
                ><a-button size="small" @click="void copy(template.id)"><CopyOutlined />复制</a-button
                ><a-button size="small" danger @click="void archive(template.id)"><DeleteOutlined />归档</a-button>
              </td>
            </tr>
          </tbody>
        </table>
        <div v-else class="empty-template">服务端暂无报告模板。</div>
      </div>
    </div></AppLayout
  >
</template>

<style scoped lang="scss">
.templates-page {
  height: 100%;
  max-width: var(--q-page-max);
  margin: 0 auto;
  overflow: auto;
  padding: 24px clamp(20px, 4vw, 48px) 48px;
}
.template-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  max-width: var(--q-page-max);
  margin: 0 auto 15px;
}
.template-toolbar .ant-input {
  width: 330px;
}
.template-toolbar .ant-select {
  width: 150px;
}
.template-toolbar > span {
  margin-left: auto;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.template-table {
  max-width: var(--q-page-max);
  margin: 0 auto;
  padding: 15px;
  box-shadow: none;
}
table {
  width: 100%;
  border-collapse: collapse;
  color: var(--q-text-body);
  font-size: 12px;
}
th,
td {
  padding: 15px 10px;
  border-bottom: 1px solid var(--q-border);
  text-align: left;
}
th {
  color: var(--q-text-primary);
  background: var(--q-table-header-bg);
  font-weight: 500;
}
.template-name {
  display: flex;
  align-items: center;
  gap: 9px;
}
.template-name span {
  display: grid;
  width: 30px;
  height: 30px;
  place-items: center;
  border-radius: 7px;
  font-size: 17px;
}
.template-name strong {
  color: var(--q-text-primary);
  font-weight: 500;
}
td .ant-btn {
  margin-right: 4px;
  padding: 0 6px;
  font-size: var(--q-meta-size);
}
@media (max-width: 760px) {
  .templates-page {
    padding: 16px 12px 32px;
  }

  .template-toolbar {
    align-items: stretch;
    flex-direction: column;
  }

  .template-toolbar .ant-input,
  .template-toolbar .ant-select {
    width: 100%;
  }

  .template-toolbar > span {
    margin-left: 0;
  }

  .template-table {
    overflow-x: auto;
  }
}
</style>
