<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { PlusOutlined, SearchOutlined } from '@ant-design/icons-vue'
import { RouterLink } from 'vue-router'
import AppLayout from '@/layouts/AppLayout.vue'
import ProjectCard from '@/components/project/ProjectCard.vue'
import { getApiErrorMessage } from '@/api/client'
import { getProjectPage } from '@/services/project.service'
import type { Project } from '@/types'

const search = ref('')
const filter = ref('全部类型')
const filters = ['全部类型', '找矿预测', '区域调查', '资源调查', '工程分析', '地质灾害风险评估', '空间分析']
const projects = ref<Project[]>([])
const total = ref(0)
const currentPage = ref(1)
const pageSize = ref(20)
const loading = ref(false)
const error = ref('')
let requestVersion = 0
let searchTimer: ReturnType<typeof setTimeout> | undefined

const load = async (): Promise<void> => {
  const version = ++requestVersion
  loading.value = true
  error.value = ''
  try {
    const result = await getProjectPage({
      keyword: search.value,
      type: filter.value === '全部类型' ? undefined : filter.value,
      page: currentPage.value,
      pageSize: pageSize.value,
    })
    if (version !== requestVersion) return
    projects.value = result.items
    total.value = result.total
  } catch (reason: unknown) {
    if (version !== requestVersion) return
    projects.value = []
    error.value = getApiErrorMessage(reason, '项目加载失败')
  } finally {
    if (version === requestVersion) loading.value = false
  }
}

const reloadFromFirstPage = (): void => {
  currentPage.value = 1
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(() => void load(), 300)
}

watch([search, filter], reloadFromFirstPage)
onMounted(() => void load())
</script>

<template>
  <AppLayout>
    <div class="projects-page">
      <div class="projects-hero">
        <div>
          <div class="eyebrow">PROJECT HUB / 01</div>
          <h1>我的项目</h1>
          <p>在统一的地矿智能工作空间中管理您的分析任务与项目数据。</p>
        </div>
        <RouterLink to="/projects/new"
          ><a-button type="primary" size="large"><PlusOutlined />新建项目</a-button></RouterLink
        >
      </div>
      <div class="projects-toolbar">
        <a-input v-model:value="search" placeholder="搜索项目名称或描述" size="large"
          ><template #prefix><SearchOutlined /></template
        ></a-input>
        <a-select v-model:value="filter" size="large" :options="filters.map((item) => ({ label: item, value: item }))" />
        <span class="project-count">共 {{ total }} 个项目</span>
      </div>
      <a-alert v-if="error" type="error" :message="error" show-icon closable @close="error = ''" />
      <div class="section-heading">
        <h2>最近项目</h2>
        <span>按最近更新时间排序</span>
      </div>
      <div class="project-grid">
        <ProjectCard v-for="project in projects" :key="project.id" :project="project" />
        <div v-if="!loading && projects.length === 0" class="empty-state panel">没有找到匹配的项目</div>
        <div v-if="loading" class="empty-state panel">正在加载项目…</div>
      </div>
      <div v-if="total > 0" class="projects-pagination">
        <a-pagination
          v-model:current="currentPage"
          v-model:page-size="pageSize"
          :total="total"
          :page-size-options="['20', '50', '100']"
          show-size-changer
          show-quick-jumper
          @change="load"
          @show-size-change="load"
        />
      </div>
      <div class="projects-tip panel">
        <span class="tip-icon">✦</span>
        <div>
          <strong>从项目工作台开始</strong>
          <p>选择一个项目进入三栏工作台，使用左侧图层树、中间 GIS 地图和右侧 QCopilot 完成一次分析。</p>
        </div>
      </div>
    </div>
  </AppLayout>
</template>

<style scoped lang="scss">
.projects-page {
  height: 100%;
  overflow: auto;
  padding: 24px clamp(20px, 4vw, 48px) 48px;
  background: var(--q-page-ambient);
}
.projects-hero {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  max-width: var(--q-page-max);
  margin: 0 auto 24px;
}
.projects-hero h1 {
  margin: 9px 0 6px;
  color: var(--q-text-primary);
  font-size: 30px;
  font-weight: 600;
}
.projects-hero p {
  margin: 0;
  color: var(--q-text-secondary);
}
.projects-hero :deep(.ant-btn) {
  box-shadow: 0 8px 24px rgba(47, 128, 237, 0.2);
}
.projects-toolbar {
  display: flex;
  max-width: var(--q-page-max);
  align-items: center;
  gap: 12px;
  margin: 0 auto 24px;
  flex-wrap: wrap;
}
.projects-toolbar :deep(.ant-input-affix-wrapper) {
  width: min(100%, 420px);
  max-width: 420px;
  flex: 1 1 320px;
}
.projects-toolbar :deep(.ant-select) {
  width: 160px;
}
.project-count {
  margin-left: auto;
  color: var(--q-text-muted);
  font-size: 12px;
}
.section-heading {
  display: flex;
  max-width: var(--q-page-max);
  align-items: baseline;
  gap: 12px;
  margin: 0 auto 14px;
}
.section-heading h2 {
  margin: 0;
  color: var(--q-text-primary);
  font-size: 19px;
}
.section-heading span {
  color: var(--q-text-muted);
  font-size: 12px;
}
.project-grid {
  display: grid;
  max-width: var(--q-page-max);
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 16px;
  margin: 0 auto;
}
.empty-state {
  grid-column: 1 / -1;
  padding: 50px;
  color: var(--q-text-secondary);
  text-align: center;
}
.projects-pagination {
  display: flex;
  justify-content: flex-end;
  max-width: var(--q-page-max);
  margin: 18px auto 0;
}
.projects-tip {
  display: flex;
  max-width: var(--q-page-max);
  align-items: center;
  gap: 14px;
  margin: 34px auto 0;
  padding: 16px 20px;
  box-shadow: none;
}
.tip-icon {
  display: grid;
  width: 33px;
  height: 33px;
  place-items: center;
  border-radius: 50%;
  color: var(--q-primary);
  background: var(--q-info-bg);
}
.projects-tip strong {
  color: var(--q-text-primary);
}
.projects-tip p {
  margin: 5px 0 0;
  color: var(--q-text-muted);
  font-size: 12px;
}
@media (max-width: 900px) {
  .project-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 640px) {
  .projects-page {
    padding: 16px 12px 32px;
  }

  .projects-hero {
    align-items: flex-start;
    flex-direction: column;
    gap: 16px;
  }

  .projects-hero :deep(.ant-btn) {
    width: 100%;
  }

  .projects-toolbar,
  .section-heading,
  .projects-pagination {
    align-items: stretch;
  }

  .projects-toolbar {
    flex-direction: column;
  }

  .projects-toolbar :deep(.ant-input-affix-wrapper),
  .projects-toolbar :deep(.ant-select) {
    width: 100%;
    max-width: none;
  }

  .project-count {
    margin-left: 0;
  }

  .project-grid {
    grid-template-columns: 1fr;
  }
}
</style>
