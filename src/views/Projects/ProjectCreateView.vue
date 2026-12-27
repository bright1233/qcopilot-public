<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import AppLayout from '@/layouts/AppLayout.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import { createProject } from '@/services/project.service'
import { useProjectStore } from '@/stores/project'

const router = useRouter()
const projectStore = useProjectStore()
const saving = ref(false)
const errorMessage = ref('')
const form = reactive({ name: '', description: '', type: '找矿预测', color: '#2f80ed' })
const types = ['找矿预测', '区域调查', '资源调查', '工程分析', '地质灾害风险评估', '空间分析']

const save = async (): Promise<void> => {
  if (!form.name.trim()) {
    errorMessage.value = '项目名称不能为空'
    return
  }
  saving.value = true
  errorMessage.value = ''
  try {
    const project = await createProject({ ...form, name: form.name.trim() })
    projectStore.projects.unshift(project)
    projectStore.loaded = true
    await router.push(`/project/${project.id}`)
  } catch (error: unknown) {
    errorMessage.value = error instanceof Error ? error.message : '项目创建失败'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <AppLayout>
    <div class="project-create-page">
      <PageHeader
        eyebrow="PROJECT HUB / 01"
        title="新建项目"
        description="项目创建后将写入服务端 PostgreSQL，并作为后续数据、工作流和报告的权限边界。"
      >
        <a-button @click="router.push('/projects')">取消</a-button>
        <a-button type="primary" :loading="saving" @click="save">创建项目</a-button>
      </PageHeader>
      <section class="create-card panel">
        <a-alert v-if="errorMessage" type="error" :message="errorMessage" show-icon closable @close="errorMessage = ''" />
        <a-form layout="vertical">
          <a-form-item label="项目名称" required
            ><a-input v-model:value="form.name" :maxlength="255" placeholder="输入项目名称"
          /></a-form-item>
          <a-form-item label="项目类型"
            ><a-select v-model:value="form.type" :options="types.map((item) => ({ label: item, value: item }))"
          /></a-form-item>
          <a-form-item label="项目描述"
            ><a-textarea
              v-model:value="form.description"
              :rows="5"
              :maxlength="10000"
              show-count
              placeholder="说明项目范围、数据来源和分析目标"
          /></a-form-item>
          <a-form-item label="项目标识色"
            ><input v-model="form.color" class="color-input" type="color" aria-label="项目标识色"
          /></a-form-item>
        </a-form>
      </section>
    </div>
  </AppLayout>
</template>

<style scoped lang="scss">
.project-create-page {
  height: 100%;
  overflow: auto;
  padding: 24px clamp(20px, 4vw, 48px) 48px;
  background: var(--q-page-ambient);
}
.create-card {
  width: min(100%, 760px);
  margin: 24px auto;
  padding: 24px;
}
.create-card :deep(.ant-form-item) {
  max-width: 620px;
}
.color-input {
  width: 48px;
  height: 32px;
  padding: 2px;
  border: 1px solid var(--q-border);
  border-radius: 5px;
  background: transparent;
  cursor: pointer;
}
@media (max-width: 760px) {
  .project-create-page {
    padding: 16px 12px 32px;
  }

  .create-card {
    margin: 12px auto;
    padding: 18px;
  }
}
</style>
