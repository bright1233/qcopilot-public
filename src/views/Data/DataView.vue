<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { DatabaseOutlined, FileOutlined, FolderOpenOutlined, ReloadOutlined, SearchOutlined, UploadOutlined } from '@ant-design/icons-vue'
import AppLayout from '@/layouts/AppLayout.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import MetricCard from '@/components/common/MetricCard.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import DistributionChart from '@/components/common/DistributionChart.vue'
import {
  createDataAsset,
  createDataSource,
  deleteDataAsset,
  deleteDataSource,
  getDataAssets,
  getDataPreview,
  getDataSources,
  getDataSourceSchema,
  getDataSummary,
  refreshDataSourceSchema,
  updateDataAsset,
  updateDataSource,
  uploadDataAsset,
  testDataSourceConnection,
  type ApiDataSource,
  type DataPreview,
  type DataSourceSchema,
} from '@/services/data.service'
import { getStorageSummary, type StorageSummary } from '@/services/storage.service'
import { useProjectStore } from '@/stores/project'
import type { DataAsset, DataSummary } from '@/types'
import { getApiErrorMessage } from '@/api/client'

const projectStore = useProjectStore()
const route = useRoute()
const router = useRouter()
const assets = ref<DataAsset[]>([])
const summary = ref<DataSummary>({ total: 0, vector: 0, raster: 0, files: 0, services: 0 })
const dataSources = ref<ApiDataSource[]>([])
const storage = ref<StorageSummary>({
  usedBytes: 0,
  capacityBytes: null,
  usagePercent: null,
  status: 'unavailable',
  usedLabel: '—',
  capacityLabel: null,
  measurementBasis: '容量统计未加载',
})
const loading = ref(false)
const loadError = ref('')
const search = ref('')
const type = ref('全部类型')
const status = ref('全部状态')
const tabSlugs: Record<string, string> = {
  数据目录: 'catalog',
  数据源: 'sources',
  图层管理: 'layers',
  文件管理: 'files',
  数据库连接: 'connections',
  服务管理: 'services',
}
const tabBySlug = Object.fromEntries(Object.entries(tabSlugs).map(([label, slug]) => [slug, label])) as Record<string, string>
const activeTab = ref(tabBySlug[String(route.params.section)] ?? '数据目录')
const currentPage = ref(1)
const pageSize = 8
const tabs = ['数据目录', '数据源', '图层管理', '文件管理', '数据库连接', '服务管理']
const filteredAssets = computed(() =>
  assets.value.filter(
    (item) =>
      `${item.name} ${item.source} ${item.tags.join(' ')}`.toLowerCase().includes(search.value.trim().toLowerCase()) &&
      (type.value === '全部类型' || item.type === type.value) &&
      (status.value === '全部状态' || item.status === status.value),
  ),
)
const sourceRows = computed(() =>
  dataSources.value.filter((source) => !/postgres|postgis|database|数据库/iu.test(`${source.type} ${source.name}`)),
)
const databaseRows = computed(() =>
  dataSources.value.filter((source) => /postgres|postgis|database|数据库/iu.test(`${source.type} ${source.name}`)),
)
const visibleAssets = computed(() =>
  filteredAssets.value.filter((item) => {
    if (activeTab.value === '图层管理') return item.type === '矢量图层' || item.type === '栅格图层'
    if (activeTab.value === '文件管理') return item.type === '文件'
    if (activeTab.value === '服务管理') return item.type === '服务'
    if (activeTab.value === '数据库连接') return item.source.includes('PostGIS')
    if (activeTab.value === '数据源') return item.source !== '文件上传'
    return true
  }),
)
const pagedAssets = computed(() => visibleAssets.value.slice((currentPage.value - 1) * pageSize, currentPage.value * pageSize))
const distributionData = computed(() => [
  { name: '矢量图层', value: summary.value.vector },
  { name: '栅格图层', value: summary.value.raster },
  { name: '文件', value: summary.value.files },
  { name: '服务', value: summary.value.services },
])
type AssetForm = Pick<DataAsset, 'name' | 'type' | 'source' | 'project' | 'projectId' | 'crs' | 'status' | 'size' | 'tags'>
const editModalOpen = ref(false)
const editingAssetId = ref<string | null>(null)
const previewAsset = ref<DataAsset | null>(null)
const previewData = ref<DataPreview | null>(null)
const previewLoading = ref(false)
const selectedFile = ref<File | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)
const connectionModalOpen = ref(false)
const connectionSaved = ref(false)
const connectionTestState = ref<Record<string, string>>({})
const schemaModalOpen = ref(false)
const schemaLoading = ref(false)
const schemaRefreshing = ref(false)
const schemaSource = ref<ApiDataSource | null>(null)
const schemaData = ref<DataSourceSchema | null>(null)
const editingSourceId = ref<string | null>(null)
const assetForm = ref<AssetForm>({
  name: '',
  type: '矢量图层',
  source: '文件上传',
  project: '',
  projectId: undefined,
  crs: 'EPSG:4490',
  status: '审核中',
  size: '—',
  tags: [],
})
const projectOptions = computed(() => projectStore.projects.map((project) => ({ label: project.name, value: project.id })))
const storageWidth = computed(() => (storage.value.usagePercent === null ? '0%' : `${Math.min(storage.value.usagePercent, 100)}%`))
const storageDescription = computed(() =>
  storage.value.capacityLabel ? `${storage.value.usedLabel} / ${storage.value.capacityLabel}` : `${storage.value.usedLabel}（容量未配置）`,
)
const connectionForm = ref({ name: '', type: 'postgresql_postgis', connection_ref: '', project_scope: [] as string[], read_only: true })
watch([search, type, status, activeTab], () => {
  currentPage.value = 1
})
watch(activeTab, (value) => {
  const slug = tabSlugs[value]
  const target = slug ? `/data/${slug}` : '/data'
  if (route.path !== target) void router.replace(target)
})
watch(
  () => route.params.section,
  (value) => {
    const next = tabBySlug[String(value ?? '')]
    if (next && next !== activeTab.value) activeTab.value = next
  },
)
const openAssetModal = (asset?: DataAsset): void => {
  editingAssetId.value = asset?.id ?? null
  selectedFile.value = null
  assetForm.value = asset
    ? {
        name: asset.name,
        type: asset.type,
        source: asset.source,
        project: asset.project,
        projectId: asset.projectId,
        crs: asset.crs,
        status: asset.status,
        size: asset.size,
        tags: asset.tags,
      }
    : {
        name: '',
        type: '矢量图层',
        source: '文件上传',
        project: '',
        projectId: projectStore.currentProject?.id ?? projectStore.projects[0]?.id,
        crs: 'EPSG:4490',
        status: '审核中',
        size: '—',
        tags: [],
      }
  editModalOpen.value = true
}
const onFileSelected = (event: Event): void => {
  selectedFile.value = (event.target as HTMLInputElement).files?.[0] ?? null
}
const openPreview = async (asset: DataAsset): Promise<void> => {
  previewAsset.value = asset
  previewData.value = null
  previewLoading.value = true
  try {
    previewData.value = await getDataPreview(asset.id)
  } catch (error: unknown) {
    loadError.value = getApiErrorMessage(error, '数据预览失败')
  } finally {
    previewLoading.value = false
  }
}
const saveAsset = async (): Promise<void> => {
  const form = assetForm.value
  if (!form.name.trim()) {
    loadError.value = '请输入数据资产名称'
    return
  }
  try {
    if (!form.projectId) throw new Error('请选择所属项目')
    const input = { name: form.name, type: form.type, source: form.source, project_id: form.projectId, crs: form.crs, tags: form.tags }
    const saved = editingAssetId.value
      ? await updateDataAsset(editingAssetId.value, { ...input, status: form.status })
      : await createDataAsset(input)
    if (selectedFile.value) await uploadDataAsset(saved.id, selectedFile.value)
    await loadData()
    editModalOpen.value = false
    selectedFile.value = null
    loadError.value = ''
  } catch (error: unknown) {
    loadError.value = getApiErrorMessage(error, '数据资产保存失败')
  }
}
const openSourceModal = (source?: ApiDataSource): void => {
  editingSourceId.value = source?.id ?? null
  connectionSaved.value = false
  connectionForm.value = source
    ? {
        name: source.name,
        type: source.type,
        connection_ref: source.connection_ref ?? '',
        project_scope: source.project_scope ?? [],
        read_only: source.read_only,
      }
    : {
        name: '',
        type: 'postgresql_postgis',
        connection_ref: '',
        project_scope: projectStore.currentProject?.id ? [projectStore.currentProject.id] : [],
        read_only: true,
      }
  connectionModalOpen.value = true
}
const saveConnection = async (): Promise<void> => {
  if (!connectionForm.value.name.trim()) {
    loadError.value = '请输入数据源名称'
    return
  }
  if (!editingSourceId.value && !connectionForm.value.connection_ref.trim()) {
    loadError.value = '请输入凭据引用或连接配置'
    return
  }
  try {
    if (editingSourceId.value) {
      const changes: { name: string; connection_ref?: string; project_scope: string[]; read_only: boolean } = {
        name: connectionForm.value.name,
        project_scope: connectionForm.value.project_scope,
        read_only: connectionForm.value.read_only,
      }
      if (connectionForm.value.connection_ref.trim()) changes.connection_ref = connectionForm.value.connection_ref.trim()
      await updateDataSource(editingSourceId.value, changes)
    } else await createDataSource(connectionForm.value)
    await loadData()
    connectionSaved.value = true
    connectionModalOpen.value = false
    loadError.value = ''
  } catch (error: unknown) {
    loadError.value = getApiErrorMessage(error, '数据源保存失败')
  }
}
const removeAsset = async (asset: DataAsset): Promise<void> => {
  if (!window.confirm(`确定删除数据资产“${asset.name}”吗？删除后关联文件和元数据不可恢复。`)) return
  try {
    await deleteDataAsset(asset.id)
    await loadData()
  } catch (error: unknown) {
    loadError.value = getApiErrorMessage(error, '数据资产删除失败')
  }
}
const removeSource = async (source: ApiDataSource): Promise<void> => {
  if (!window.confirm(`确定删除数据源“${source.name}”吗？`)) return
  try {
    await deleteDataSource(source.id)
    await loadData()
  } catch (error: unknown) {
    loadError.value = getApiErrorMessage(error, '数据源删除失败')
  }
}
const testSource = async (source: ApiDataSource): Promise<void> => {
  connectionTestState.value = { ...connectionTestState.value, [source.id]: '测试中…' }
  try {
    const result = await testDataSourceConnection(source.id)
    const latency = result.latency_ms == null ? '' : ` · ${result.latency_ms}ms`
    connectionTestState.value = {
      ...connectionTestState.value,
      [source.id]: `${result.message}${latency}`,
    }
  } catch (error: unknown) {
    connectionTestState.value = {
      ...connectionTestState.value,
      [source.id]: getApiErrorMessage(error, '连接测试失败'),
    }
  }
}
const openSchema = async (source: ApiDataSource): Promise<void> => {
  schemaSource.value = source
  schemaData.value = null
  schemaModalOpen.value = true
  schemaLoading.value = true
  try {
    schemaData.value = await getDataSourceSchema(source.id)
  } catch (error: unknown) {
    loadError.value = getApiErrorMessage(error, 'Schema 加载失败')
  } finally {
    schemaLoading.value = false
  }
}
const refreshSchema = async (): Promise<void> => {
  if (!schemaSource.value) return
  schemaRefreshing.value = true
  try {
    await refreshDataSourceSchema(schemaSource.value.id, { mode: 'full' })
    schemaData.value = await getDataSourceSchema(schemaSource.value.id)
  } catch (error: unknown) {
    loadError.value = getApiErrorMessage(error, 'Schema 刷新失败')
  } finally {
    schemaRefreshing.value = false
  }
}
const loadData = async (): Promise<void> => {
  loading.value = true
  loadError.value = ''
  try {
    ;[assets.value, summary.value, dataSources.value, storage.value] = await Promise.all([
      getDataAssets(projectStore.currentProject?.id),
      getDataSummary(projectStore.currentProject?.id),
      getDataSources(projectStore.currentProject?.id),
      getStorageSummary(projectStore.currentProject?.id),
    ])
    currentPage.value = 1
  } catch (error: unknown) {
    loadError.value = getApiErrorMessage(error, '数据加载失败')
  } finally {
    loading.value = false
  }
}
onMounted(async () => {
  if (!projectStore.loaded) await projectStore.loadProjects()
  void loadData()
})
watch(
  () => projectStore.currentProject?.id,
  (projectId, previousProjectId) => {
    if (projectId && projectId !== previousProjectId) void loadData()
  },
)
</script>

<template>
  <AppLayout>
    <div class="data-page">
      <aside class="data-sidebar panel">
        <h2>数据管理</h2>
        <button v-for="tab in tabs" :key="tab" type="button" :class="{ active: activeTab === tab }" @click="activeTab = tab">
          <DatabaseOutlined v-if="tab === '数据目录'" /><FolderOpenOutlined v-else-if="tab === '文件管理'" /><FileOutlined v-else />{{
            tab
          }}
        </button>
        <div class="storage">
          <span>存储空间</span>
          <div class="storage-bar"><i :style="{ width: storageWidth }" /></div>
          <small>{{ storageDescription }}</small
          ><span class="storage-note">{{ storage.measurementBasis }}</span>
        </div>
      </aside>
      <section class="data-content">
        <PageHeader
          eyebrow="DATA GOVERNANCE / 02"
          :title="activeTab"
          description="统一管理项目中的空间数据、文件、服务及相关资源，支持搜索、预览、共享与权限控制。"
        >
          <a-button :loading="loading" @click="loadData"><ReloadOutlined /></a-button
          ><a-button type="primary" @click="activeTab === '数据源' || activeTab === '数据库连接' ? openSourceModal() : openAssetModal()"
            ><UploadOutlined />{{ activeTab === '数据源' ? '新建数据源' : activeTab === '数据库连接' ? '新建连接' : '上传数据' }}</a-button
          >
        </PageHeader>
        <a-alert v-if="loadError" type="error" :message="loadError" show-icon closable @close="loadError = ''" />
        <div class="metric-grid">
          <MetricCard
            label="全部数据"
            :value="summary.total.toLocaleString()"
            hint="服务端实时统计"
            icon="▱"
            color="var(--q-chart-blue)"
          /><MetricCard
            label="矢量图层"
            :value="summary.vector.toLocaleString()"
            hint="服务端实时统计"
            icon="▰"
            color="var(--q-success)"
          /><MetricCard
            label="栅格图层"
            :value="summary.raster.toLocaleString()"
            hint="服务端实时统计"
            icon="▦"
            color="var(--q-primary-hover)"
          /><MetricCard
            label="文件"
            :value="summary.files.toLocaleString()"
            hint="服务端实时统计"
            icon="▰"
            color="var(--q-chart-yellow)"
          /><MetricCard
            label="服务"
            :value="summary.services.toLocaleString()"
            hint="服务端实时统计"
            icon="↗"
            color="var(--q-primary-hover)"
          />
        </div>
        <div class="table-panel panel">
          <template v-if="activeTab === '数据源' || activeTab === '数据库连接'">
            <div class="section-toolbar">
              <strong>{{ activeTab === '数据库连接' ? '数据库连接' : '数据源列表' }}</strong
              ><span>共 {{ (activeTab === '数据库连接' ? databaseRows : sourceRows).length }} 个</span>
            </div>
            <div class="table-scroll data-source-table">
              <table>
                <thead>
                  <tr>
                    <th>名称</th>
                    <th>类型</th>
                    <th>状态</th>
                    <th>访问范围</th>
                    <th>凭据引用</th>
                    <th>更新时间</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="source in activeTab === '数据库连接' ? databaseRows : sourceRows" :key="source.id">
                    <td>
                      <strong>{{ source.name }}</strong>
                    </td>
                    <td>{{ source.type }}</td>
                    <td><StatusTag :value="source.status === 'active' ? '已连接' : '已停用'" /></td>
                    <td>{{ source.project_scope.length ? source.project_scope.join('、') : '全局' }}</td>
                    <td>
                      <code>{{ source.connection_ref ?? '服务端已保存' }}</code>
                    </td>
                    <td>{{ source.updated_at.replace('T', ' ').slice(0, 16) }}</td>
                    <td>
                      <a-button size="small" :loading="connectionTestState[source.id] === '测试中…'" @click="void testSource(source)"
                        >测试连接</a-button
                      ><a-button size="small" @click="void openSchema(source)">Schema</a-button
                      ><a-button size="small" @click="void (schemaSource?.id === source.id ? refreshSchema() : openSchema(source))"
                        >刷新 Schema</a-button
                      ><a-button size="small" @click="openSourceModal(source)">编辑</a-button
                      ><a-button size="small" danger @click="void removeSource(source)">删除</a-button
                      ><small class="connection-test-result">{{ connectionTestState[source.id] ?? '' }}</small>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div v-if="!(activeTab === '数据库连接' ? databaseRows : sourceRows).length" class="empty-table">
              {{ activeTab === '数据库连接' ? '服务端暂无 PostgreSQL/PostGIS 连接。' : '服务端暂无非数据库数据源。' }}
            </div>
          </template>
          <template v-else>
            <div class="filter-row">
              <a-input v-model:value="search" placeholder="搜索名称、描述、标签..." allow-clear
                ><template #prefix><SearchOutlined /></template></a-input
              ><a-select
                v-model:value="type"
                :options="['全部类型', '矢量图层', '栅格图层', '文件', '服务'].map((value) => ({ label: value, value }))"
              /><a-select
                v-model:value="status"
                :options="['全部状态', '已发布', '已上传', '审核中', '运行中'].map((value) => ({ label: value, value }))"
              /><a-button type="primary" @click="loadData">刷新筛选结果</a-button>
            </div>
            <div v-if="loading" class="empty-table"><a-spin />正在加载服务端数据…</div>
            <div v-else-if="!pagedAssets.length" class="empty-table">当前筛选条件下暂无服务端数据。</div>
            <div v-else class="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>名称</th>
                    <th>类型</th>
                    <th>数据源</th>
                    <th>项目关联</th>
                    <th>坐标系</th>
                    <th>状态</th>
                    <th>最后更新时间</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="asset in pagedAssets" :key="asset.id">
                    <td>
                      <strong>{{ asset.name }}</strong
                      ><small
                        ><span v-for="tag in asset.tags" :key="tag">{{ tag }}</span></small
                      ><small v-if="asset.isDemo" class="provenance-warning"
                        >演示数据{{ asset.seedVersion ? ` · ${asset.seedVersion}` : '' }}</small
                      ><small v-if="asset.sourceDescription" class="provenance-note">{{ asset.sourceDescription }}</small>
                    </td>
                    <td>{{ asset.type }}</td>
                    <td>{{ asset.sourceType ?? asset.source }}</td>
                    <td>{{ asset.project }}</td>
                    <td>{{ asset.crs }}</td>
                    <td>
                      <StatusTag :value="asset.status" /><small v-if="asset.degraded" class="provenance-warning"
                        >降级{{ asset.degradedReason ? ` · ${asset.degradedReason}` : '' }}</small
                      >
                    </td>
                    <td>{{ asset.updatedAt }}</td>
                    <td>
                      <a-button size="small" @click="void openPreview(asset)">预览</a-button
                      ><a-button size="small" @click="openAssetModal(asset)">编辑</a-button
                      ><a-button size="small" danger @click="void removeAsset(asset)">删除</a-button>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div class="pagination">
              共 {{ visibleAssets.length }} 条
              <a-pagination
                v-model:current="currentPage"
                size="small"
                :total="visibleAssets.length"
                :page-size="pageSize"
                :show-size-changer="false"
                @change="currentPage = $event"
              />
            </div>
          </template>
        </div>
      </section>
      <aside class="data-insight panel">
        <h3>
          数据源概览 <small>已注册 {{ dataSources.length }}</small>
        </h3>
        <div v-for="item in dataSources" :key="item.id" class="source-item">
          <span class="source-icon">▱</span>
          <div>
            <strong>{{ item.name }}</strong
            ><StatusTag :value="item.status === 'active' ? '已连接' : '已停用'" /><small class="source-type"
              >{{ item.type }} · 服务端状态</small
            >
          </div>
        </div>
        <div v-if="dataSources.length === 0" class="empty-source">暂无已注册数据源</div>
        <div class="distribution">
          <h3>数据类型分布</h3>
          <DistributionChart :data="distributionData" :total="summary.total" />
          <ul>
            <li>
              <i class="blue" />矢量图层 <b>{{ summary.vector.toLocaleString() }}</b>
            </li>
            <li>
              <i class="green" />栅格图层 <b>{{ summary.raster.toLocaleString() }}</b>
            </li>
            <li>
              <i class="purple" />文件 <b>{{ summary.files.toLocaleString() }}</b>
            </li>
            <li>
              <i class="yellow" />服务 <b>{{ summary.services.toLocaleString() }}</b>
            </li>
          </ul>
        </div>
      </aside>
    </div>
    <a-modal
      v-model:open="editModalOpen"
      :title="editingAssetId ? '编辑数据资产' : '上传数据'"
      ok-text="保存"
      cancel-text="取消"
      @ok="saveAsset"
      ><a-form layout="vertical"
        ><a-form-item label="名称"><a-input v-model:value="assetForm.name" placeholder="输入数据名称" /></a-form-item
        ><a-form-item label="类型"
          ><a-select
            v-model:value="assetForm.type"
            :options="['矢量图层', '栅格图层', '文件', '服务'].map((value) => ({ label: value, value }))" /></a-form-item
        ><a-form-item label="数据源"><a-input v-model:value="assetForm.source" /></a-form-item
        ><a-form-item label="所属项目"
          ><a-select
            v-model:value="assetForm.projectId"
            :options="projectOptions"
            placeholder="选择真实项目"
            @change="assetForm.project = projectStore.projects.find((item) => item.id === $event)?.name ?? ''" /></a-form-item
        ><a-form-item label="坐标系"><a-input v-model:value="assetForm.crs" /></a-form-item
        ><a-form-item label="数据文件"
          ><input ref="fileInput" type="file" @change="onFileSelected" /><small v-if="selectedFile" class="form-hint"
            >待上传：{{ selectedFile.name }}（{{ selectedFile.size.toLocaleString() }} bytes）</small
          ><small v-else class="form-hint">可选；保存元数据后，文件将上传到服务端受控存储。</small></a-form-item
        ></a-form
      ></a-modal
    >
    <a-modal v-if="previewAsset" :open="Boolean(previewAsset)" title="数据预览" :footer="null" @cancel="previewAsset = null"
      ><div class="preview-card">
        <h3>{{ previewAsset.name }}</h3>
        <p>来源：{{ previewAsset.source }}　大小：{{ previewAsset.size }}</p>
        <p v-if="previewData?.checksum">SHA-256：{{ previewData.checksum }}</p>
        <a-spin v-if="previewLoading" /><template v-else-if="previewData?.available">
          <pre v-if="previewData.text" class="preview-text">{{ previewData.text }}</pre>
          <table v-else-if="previewData.columns.length" class="preview-table">
            <thead>
              <tr>
                <th v-for="column in previewData.columns" :key="column">{{ column }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(row, rowIndex) in previewData.rows" :key="rowIndex">
                <td v-for="(value, columnIndex) in row" :key="columnIndex">{{ value }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else>文件已保存，当前接口未返回可展示的表格内容。</p></template
        ><a-alert v-else type="info" :message="previewData?.message ?? '该资产尚未上传文件。'" show-icon /><a-button
          type="primary"
          @click="previewAsset = null"
          >关闭预览</a-button
        >
      </div></a-modal
    >
    <a-modal
      v-model:open="connectionModalOpen"
      :title="editingSourceId ? '编辑数据源' : activeTab === '数据库连接' ? '新建数据库连接' : '新建数据源'"
      :ok-text="editingSourceId ? '保存修改' : '保存数据源'"
      cancel-text="取消"
      @ok="saveConnection"
      ><a-form layout="vertical"
        ><a-form-item label="连接名称"><a-input v-model:value="connectionForm.name" placeholder="例如：PostGIS-化探库" /></a-form-item
        ><a-form-item label="连接类型"
          ><a-select
            v-model:value="connectionForm.type"
            :disabled="Boolean(editingSourceId)"
            :options="[
              { label: 'PostGIS', value: 'postgresql_postgis' },
              { label: 'GeoServer', value: 'geoserver' },
            ]" /></a-form-item
        ><a-form-item label="凭据引用"
          ><a-input v-model:value="connectionForm.connection_ref" placeholder="例如：secret://data-source/postgis" /><small
            class="form-hint"
            >只填写服务端凭据引用，不在浏览器保存密码或连接串。</small
          ></a-form-item
        ><a-form-item label="只读访问"><a-switch v-model:checked="connectionForm.read_only" /></a-form-item
        ><a-alert v-if="connectionSaved" message="数据源已保存到服务端" type="success" show-icon /></a-form
    ></a-modal>
    <a-modal v-model:open="schemaModalOpen" :title="`Schema：${schemaSource?.name ?? ''}`" :footer="null" width="860px">
      <div class="schema-modal">
        <div class="schema-toolbar">
          <span v-if="schemaData">版本 {{ schemaData.schema_version }} · {{ schemaData.tables.length }} 张表</span>
          <span v-else>读取服务端 Schema 注册表</span>
          <a-button size="small" :loading="schemaRefreshing" :disabled="!schemaData" @click="void refreshSchema">刷新 Schema</a-button>
        </div>
        <a-spin v-if="schemaLoading" />
        <div v-else-if="!schemaData?.tables.length" class="empty-table">当前数据源暂无已注册 Schema。</div>
        <div v-else class="schema-tables">
          <section v-for="table in schemaData.tables" :key="`${table.schema}.${table.table}`" class="schema-table">
            <div class="schema-table-head">
              <strong>{{ table.schema }}.{{ table.table }}</strong
              ><span>{{ table.columns.length }} 列</span>
            </div>
            <table>
              <thead>
                <tr>
                  <th>列名</th>
                  <th>类型</th>
                  <th>可空</th>
                  <th>主键</th>
                  <th>空间信息</th>
                  <th>查询</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="column in table.columns" :key="column.column">
                  <td>{{ column.column }}</td>
                  <td>{{ column.data_type }}</td>
                  <td>{{ column.nullable ? '是' : '否' }}</td>
                  <td>{{ column.primary_key ? '是' : '否' }}</td>
                  <td>{{ column.geometry_type ? `${column.geometry_type}${column.srid ? ` / EPSG:${column.srid}` : ''}` : '—' }}</td>
                  <td>{{ column.queryable ? '允许' : '禁止' }}</td>
                </tr>
              </tbody>
            </table>
          </section>
        </div>
      </div>
    </a-modal>
  </AppLayout>
</template>

<style scoped lang="scss">
.data-page {
  display: grid;
  height: 100%;
  min-height: 0;
  grid-template-columns: 190px minmax(650px, 1fr) 300px;
  gap: 9px;
  padding: 9px;
}
.data-sidebar,
.data-insight {
  min-height: 0;
  padding: 15px 12px;
  overflow: auto;
  box-shadow: none;
}
.data-sidebar h2 {
  margin: 0 0 18px 5px;
  font-size: 17px;
}
.data-sidebar button {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 10px;
  margin: 3px 0;
  padding: 11px 10px;
  border: 0;
  border-radius: 7px;
  color: var(--q-text-secondary);
  background: transparent;
  text-align: left;
  cursor: pointer;
}
.data-sidebar button:hover,
.data-sidebar button.active {
  color: var(--q-text-on-primary);
  background: var(--q-sidebar-item-active);
}
.storage {
  margin-top: auto;
  padding: 12px 5px 0;
  border-top: 1px solid var(--q-border);
  color: var(--q-text-secondary);
}
.storage span,
.storage small {
  display: block;
}
.storage small {
  margin-top: 8px;
  font-size: var(--q-meta-size);
}
.storage a,
.more-link {
  display: block;
  margin-top: 8px;
  color: var(--q-primary-hover);
  font-size: var(--q-meta-size);
}
.storage-bar,
.source-progress {
  height: 6px;
  margin-top: 12px;
  overflow: hidden;
  border-radius: 5px;
  background: var(--q-progress-track);
}
.storage-bar i,
.source-progress i {
  display: block;
  width: 38%;
  height: 100%;
  border-radius: inherit;
  background: var(--q-progress-fill);
}
.data-content {
  min-width: 0;
  overflow: auto;
  padding: 15px 4px;
}
.metric-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(130px, 1fr));
  gap: 9px;
  margin-bottom: 14px;
}
.table-panel {
  padding: 13px;
  box-shadow: none;
}
.filter-row {
  display: flex;
  gap: 9px;
  margin-bottom: 13px;
}
.filter-row .ant-input {
  width: 260px;
}
.filter-row .ant-select {
  width: 130px;
}
.table-scroll {
  overflow-x: auto;
}
table {
  width: 100%;
  min-width: 900px;
  border-collapse: collapse;
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
}
th {
  color: var(--q-text-primary);
  background: var(--q-table-header-bg);
  font-weight: 500;
  text-align: left;
}
th,
td {
  padding: 12px 9px;
  border-bottom: 1px solid var(--q-table-divider);
}
td strong,
td small {
  display: block;
}
td strong {
  color: var(--q-text-primary);
  font-weight: 500;
}
td small {
  margin-top: 5px;
  color: var(--q-text-subtle);
}
td small span {
  margin-right: 5px;
  padding: 2px 4px;
  border-radius: 2px;
  background: var(--q-code-bg);
}
td .ant-btn {
  margin-right: 3px;
  padding: 0 5px;
  font-size: var(--q-meta-size);
}
.pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 15px 5px 2px;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.data-insight h3 {
  display: flex;
  justify-content: space-between;
  margin: 4px 0 15px;
  color: var(--q-text-primary);
  font-size: 15px;
}
.data-insight h3 small {
  color: var(--q-text-subtle);
  font-size: var(--q-meta-size);
  font-weight: 400;
}
.schema-modal {
  max-height: 65vh;
  overflow: auto;
}
.schema-toolbar,
.schema-table-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.schema-toolbar {
  margin-bottom: 14px;
  color: var(--q-text-secondary);
  font-size: 12px;
}
.schema-table {
  margin-bottom: 16px;
  padding: 12px;
  border: 1px solid var(--q-border);
  border-radius: 8px;
}
.schema-table-head {
  margin-bottom: 8px;
  color: var(--q-text-primary);
  font-size: 13px;
}
.schema-table-head span {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.schema-table table {
  min-width: 0;
  font-size: var(--q-meta-size);
}
.schema-table th,
.schema-table td {
  padding: 8px;
}
.source-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 11px 0;
  border-bottom: 1px solid var(--q-border);
}
.source-icon {
  display: grid;
  width: 29px;
  height: 29px;
  place-items: center;
  border-radius: 7px;
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
}
.source-item > div {
  min-width: 0;
  flex: 1;
}
.source-item strong {
  display: block;
  overflow: hidden;
  margin-bottom: 5px;
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.source-item > small {
  color: var(--q-text-subtle);
  font-size: var(--q-meta-size);
}
.source-progress {
  height: 4px;
  margin-top: 6px;
}
.source-progress i {
  width: 66%;
}
.distribution {
  margin-top: 20px;
  padding-top: 16px;
  border-top: 1px solid var(--q-border);
}
.donut {
  display: grid;
  width: 116px;
  height: 116px;
  margin: 16px auto;
  place-items: center;
  border: 15px solid var(--q-chart-blue);
  border-right-color: var(--q-chart-teal);
  border-bottom-color: var(--q-chart-purple);
  border-radius: 50%;
  color: var(--q-text-primary);
  font-size: 16px;
  text-align: center;
}
.donut small {
  display: block;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.distribution ul {
  padding: 0;
  list-style: none;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.distribution li {
  display: flex;
  align-items: center;
  gap: 7px;
  margin: 9px 0;
}
.distribution li i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
}
.distribution li b {
  margin-left: auto;
  color: var(--q-text-primary);
  font-weight: 500;
}
.blue {
  background: var(--q-chart-blue);
}
.green {
  background: var(--q-chart-teal);
}
.purple {
  background: var(--q-chart-purple);
}
.yellow {
  background: var(--q-chart-yellow);
}
@media (max-width: 1280px) {
  .data-page {
    grid-template-columns: 170px minmax(0, 1fr) 250px;
  }
  .metric-grid {
    grid-template-columns: repeat(3, minmax(120px, 1fr));
  }
}
@media (max-width: 1080px) {
  .data-page {
    grid-template-columns: 170px minmax(0, 1fr);
  }
  .data-insight {
    display: none;
  }
  .metric-grid {
    grid-template-columns: repeat(2, minmax(120px, 1fr));
  }
}
.storage-bar i,
.source-progress i {
  width: 0;
}
.section-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 14px;
  color: var(--q-text-primary);
}
.section-toolbar span {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.data-source-table table {
  min-width: 840px;
}
.data-source-table code {
  color: var(--q-code-text);
  font-size: var(--q-meta-size);
}
.empty-table {
  padding: 42px 15px;
  color: var(--q-text-secondary);
  text-align: center;
}
.empty-table .ant-spin {
  margin-right: 10px;
}
.preview-card h3 {
  margin-top: 0;
  color: var(--q-text-primary);
}
.preview-map {
  display: grid;
  min-height: 150px;
  place-items: center;
  margin: 12px 0;
  border: 1px solid var(--q-border);
  border-radius: 8px;
  color: var(--q-primary-hover);
  background: var(--q-bg-surface-soft);
}
.preview-card p {
  color: var(--q-text-secondary);
  font-size: 12px;
}

/* Theme/layout normalization: keep data operations readable in both themes. */
.data-page {
  grid-template-columns: var(--q-sidebar-width) minmax(0, 1fr) var(--q-context-width);
  gap: 16px;
  padding: 16px;
}
.data-sidebar,
.data-insight {
  border: 1px solid var(--q-border);
  border-radius: var(--q-radius);
  background: var(--q-bg-surface);
}
.data-sidebar {
  display: flex;
  flex-direction: column;
}
.data-sidebar h2 {
  color: var(--q-text-primary);
}
.data-sidebar button {
  color: var(--q-text-secondary);
}
.data-sidebar button:hover {
  color: var(--q-text-primary);
  background: var(--q-sidebar-item-hover);
}
.data-sidebar button.active {
  color: var(--q-sidebar-item-active-text);
  background: var(--q-sidebar-item-active);
}
.storage {
  margin-top: auto;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.storage small,
.storage a,
.more-link {
  font-size: var(--q-meta-size);
}
.storage small {
  color: var(--q-text-subtle);
}
.storage a,
.more-link {
  color: var(--q-primary-hover);
}
.storage-bar,
.source-progress {
  background: var(--q-progress-track);
}
.storage-bar i,
.source-progress i {
  background: var(--q-progress-fill);
}
.data-content {
  padding: 16px 8px 24px;
}
.metric-grid {
  gap: 16px;
  margin-bottom: 16px;
}
.table-panel {
  border: 1px solid var(--q-border);
  border-radius: var(--q-radius);
  background: var(--q-bg-surface);
}
table {
  color: var(--q-text-body);
  font-size: var(--q-body-size);
}
th {
  color: var(--q-text-primary);
  background: var(--q-table-header-bg);
}
th,
td {
  border-bottom-color: var(--q-table-divider);
}
tbody tr:hover {
  background: var(--q-table-row-hover);
}
td strong {
  color: var(--q-text-primary);
}
td small {
  color: var(--q-text-subtle);
  font-size: var(--q-meta-size);
}
td small span {
  background: var(--q-code-bg);
  color: var(--q-text-secondary);
}
td .ant-btn {
  font-size: 12px;
}
.pagination {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.data-insight h3,
.schema-table-head,
.section-toolbar,
.preview-card h3 {
  color: var(--q-text-primary);
}
.data-insight h3 small,
.schema-toolbar,
.schema-table-head span,
.section-toolbar span,
.empty-table,
.preview-card p {
  color: var(--q-text-secondary);
}
.schema-table table {
  font-size: var(--q-body-size);
}
.source-icon {
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
}
.source-item strong {
  color: var(--q-text-primary);
  font-size: var(--q-body-size);
}
.source-item > small {
  color: var(--q-text-subtle);
  font-size: var(--q-meta-size);
}
.donut {
  color: var(--q-text-primary);
}
.donut small {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.distribution ul {
  color: var(--q-text-secondary);
  font-size: var(--q-body-size);
}
.distribution li b {
  color: var(--q-text-primary);
}
.data-source-table code {
  color: var(--q-code-text);
  font-size: var(--q-meta-size);
}
.preview-map {
  color: var(--q-primary-hover);
  background: var(--q-bg-surface-soft);
}
@media (max-width: 1280px) {
  .data-page {
    grid-template-columns: var(--q-sidebar-width) minmax(0, 1fr) 260px;
  }
}
@media (max-width: 1080px) {
  .data-page {
    grid-template-columns: var(--q-sidebar-width) minmax(0, 1fr);
  }
}
@media (max-width: 760px) {
  .data-page {
    display: block;
    padding: 12px;
  }
  .data-sidebar {
    max-height: none;
    margin-bottom: 12px;
  }
  .data-content {
    padding: 8px 0 20px;
  }
  .metric-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

/* Shared layout normalization: keep the data console dense without squeezing the table. */
.data-page {
  grid-template-columns: minmax(184px, var(--q-sidebar-width)) minmax(0, 1fr) minmax(260px, var(--q-context-width));
  gap: var(--q-space-4);
  padding: var(--q-space-4);
}
.data-sidebar,
.data-insight {
  padding: var(--q-space-5) var(--q-space-4);
  border-radius: var(--q-radius);
}
.data-sidebar button.active,
.data-sidebar button:hover {
  color: var(--q-sidebar-item-active-text);
}
.data-content {
  padding: var(--q-space-5) var(--q-space-2);
}
.metric-grid {
  grid-template-columns: repeat(auto-fit, minmax(155px, 1fr));
  gap: var(--q-space-3);
}
.table-panel {
  padding: var(--q-space-4);
}
.section-toolbar,
.filter-row {
  flex-wrap: wrap;
  align-items: center;
}
@media (max-width: 1180px) {
  .data-page {
    grid-template-columns: var(--q-sidebar-width) minmax(0, 1fr);
  }

  .data-insight {
    display: none;
  }
}
@media (max-width: 760px) {
  .data-page {
    padding: 12px;
  }

  .data-content {
    padding: 8px 0 20px;
  }

  .metric-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
