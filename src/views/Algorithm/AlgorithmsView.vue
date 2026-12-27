<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  AppstoreOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  CloudDownloadOutlined,
  CodeOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  SettingOutlined,
} from '@ant-design/icons-vue'
import AppLayout from '@/layouts/AppLayout.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { getApiErrorMessage } from '@/api/client'
import {
  createProviderImportDraft,
  describeProviderAlgorithm,
  disableAlgorithm,
  discoverProviderAlgorithms,
  getAlgorithm,
  getAlgorithms,
  publishAlgorithm,
  registerAlgorithm,
  type Algorithm,
  type ProviderAlgorithm,
} from '@/services/algorithm.service'

const route = useRoute()
const router = useRouter()
const items = ref<Algorithm[]>([])
const categories = ref<string[]>([])
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const search = ref('')
const category = ref('')
const status = ref('')
const scenario = ref('')
const selected = ref<Algorithm | null>(null)
const drawerOpen = ref(false)
const registerOpen = ref(false)
const providerOpen = ref(false)
const providerLoading = ref(false)
const providerQuery = ref('')
const providerItems = ref<ProviderAlgorithm[]>([])
const providerSelected = ref<ProviderAlgorithm | null>(null)
const providerNotice = ref('')
const form = ref({
  name: '',
  label: '',
  description: '',
  category: 'vector',
  version: 'v1',
  handler: 'vector_tools.buffer',
  runtime_tool_name: 'vector.buffer',
  scenario_tags: '通用空间分析,找矿预测',
  execution_backend: 'geopandas',
  resource_class: 'cpu_light',
  input_ports: '[{"name":"input","data_type":"AnyVector"}]',
  output_ports: '[{"name":"output","data_type":"AnyVector"}]',
  parameter_schema: '{"type":"object","properties":{}}',
})

const statusLabel: Record<string, string> = { draft: '草稿', published: '已发布', disabled: '已停用' }
const scenarios = computed(() => [...new Set(items.value.flatMap((item) => item.scenario_tags ?? []))].sort())
const filtered = computed(() =>
  scenario.value ? items.value.filter((item) => (item.scenario_tags ?? []).includes(scenario.value)) : items.value,
)

const load = async (): Promise<void> => {
  loading.value = true
  error.value = ''
  try {
    const result = await getAlgorithms({ query: search.value, category: category.value || undefined, status: status.value || undefined })
    items.value = result.items
    categories.value = result.categories
    const routeId = String(route.params.algorithmId ?? '')
    if (routeId) {
      selected.value = items.value.find((item) => item.id === routeId) ?? (await getAlgorithm(routeId))
      drawerOpen.value = true
    }
  } catch (reason) {
    error.value = getApiErrorMessage(reason, '算法目录加载失败')
  } finally {
    loading.value = false
  }
}

const openDetail = (item: Algorithm): void => {
  selected.value = item
  drawerOpen.value = true
  void router.replace({ path: `/algorithms/${encodeURIComponent(item.id)}`, query: route.query })
}

const closeDetail = (): void => {
  drawerOpen.value = false
  if (route.path !== '/algorithms') void router.replace({ path: '/algorithms', query: route.query })
}

const toggleRelease = async (item: Algorithm): Promise<void> => {
  saving.value = true
  error.value = ''
  try {
    selected.value =
      item.status === 'published' ? await disableAlgorithm(item.id, item.version) : await publishAlgorithm(item.id, item.version)
    await load()
  } catch (reason) {
    error.value = getApiErrorMessage(reason, '算法状态更新失败')
  } finally {
    saving.value = false
  }
}

const submit = async (): Promise<void> => {
  saving.value = true
  error.value = ''
  try {
    await registerAlgorithm({
      name: form.value.name,
      label: form.value.label,
      description: form.value.description,
      category: form.value.category,
      version: form.value.version,
      handler: form.value.handler,
      runtime_tool_name: form.value.runtime_tool_name,
      scenario_tags: form.value.scenario_tags
        .split(',')
        .map((item) => item.trim())
        .filter(Boolean),
      execution_backend: form.value.execution_backend,
      resource_class: form.value.resource_class,
      input_ports: JSON.parse(form.value.input_ports),
      output_ports: JSON.parse(form.value.output_ports),
      parameter_schema: JSON.parse(form.value.parameter_schema),
      source_type: 'custom',
      visibility: 'private',
    })
    registerOpen.value = false
    await load()
  } catch (reason) {
    error.value = getApiErrorMessage(reason, reason instanceof SyntaxError ? 'JSON 配置格式不正确' : '算法注册失败')
  } finally {
    saving.value = false
  }
}

const loadProviderAlgorithms = async (): Promise<void> => {
  providerLoading.value = true
  providerNotice.value = ''
  try {
    const result = await discoverProviderAlgorithms('qgis', { query: providerQuery.value, limit: 100 })
    providerItems.value = result.items
    providerSelected.value = null
  } catch (reason) {
    error.value = getApiErrorMessage(reason, 'Provider算法发现失败')
  } finally {
    providerLoading.value = false
  }
}

const openProviderImport = async (): Promise<void> => {
  providerOpen.value = true
  if (!providerItems.value.length) await loadProviderAlgorithms()
}

const selectProviderAlgorithm = async (item: ProviderAlgorithm): Promise<void> => {
  providerLoading.value = true
  try {
    providerSelected.value = await describeProviderAlgorithm('qgis', item.source_algorithm_id)
  } catch (reason) {
    error.value = getApiErrorMessage(reason, 'Provider算法契约读取失败')
  } finally {
    providerLoading.value = false
  }
}

const saveProviderDraft = async (): Promise<void> => {
  if (!providerSelected.value) return
  providerLoading.value = true
  providerNotice.value = ''
  try {
    const draft = await createProviderImportDraft('qgis', providerSelected.value.source_algorithm_id)
    providerNotice.value = `已创建待审核草稿：${draft.suggested_name}`
  } catch (reason) {
    error.value = getApiErrorMessage(reason, 'Provider导入草稿创建失败')
  } finally {
    providerLoading.value = false
  }
}

const providerParameterCount = (item: ProviderAlgorithm): number =>
  Object.keys((item.parameter_schema.properties as Record<string, unknown> | undefined) ?? {}).length

watch([search, category, status], () => void load())
onMounted(() => void load())
</script>

<template>
  <AppLayout>
    <div class="algorithms-viewport">
      <div class="algorithms-page">
        <PageHeader eyebrow="ALGORITHM CATALOG / 05" title="算法管理" description="登记、审核和发布可被空间分析工作流复用的算法能力。">
          <a-space>
            <a-button @click="openProviderImport"><CloudDownloadOutlined />Provider导入</a-button>
            <a-button type="primary" @click="registerOpen = true"><PlusOutlined />注册算法</a-button>
          </a-space>
        </PageHeader>
        <a-alert v-if="error" type="error" show-icon :message="error" closable @close="error = ''" />
        <section class="algorithm-toolbar panel">
          <a-input v-model:value="search" allow-clear placeholder="搜索算法名称、描述或处理器"
            ><template #prefix><SearchOutlined /></template
          ></a-input>
          <a-select v-model:value="category" allow-clear placeholder="全部分类" style="width: 150px"
            ><a-select-option v-for="item in categories" :key="item" :value="item">{{ item }}</a-select-option></a-select
          >
          <a-select v-model:value="status" allow-clear placeholder="全部状态" style="width: 130px"
            ><a-select-option value="published">已发布</a-select-option><a-select-option value="draft">草稿</a-select-option
            ><a-select-option value="disabled">已停用</a-select-option></a-select
          >
          <a-select v-model:value="scenario" allow-clear placeholder="业务场景" style="width: 180px"
            ><a-select-option v-for="item in scenarios" :key="item" :value="item">{{ item }}</a-select-option></a-select
          >
          <a-button :loading="loading" @click="load"><ReloadOutlined />刷新</a-button>
        </section>
        <section class="algorithm-layout">
          <div class="algorithm-table panel">
            <div class="table-heading">
              <div>
                <strong>算法目录</strong><span>{{ filtered.length }} 个版本</span>
              </div>
              <small>只有已发布且运行环境可用的版本会进入工作流节点库</small>
            </div>
            <div class="algorithm-list-scroll" role="region" aria-label="算法目录" tabindex="0">
              <a-spin :spinning="loading"
                ><div v-if="!filtered.length" class="empty-state">暂无匹配算法</div>
                <div v-else class="algorithm-rows">
                  <button
                    v-for="item in filtered"
                    :key="`${item.id}@${item.version}`"
                    type="button"
                    class="algorithm-row"
                    @click="openDetail(item)"
                  >
                    <span class="algorithm-mark"><AppstoreOutlined /></span
                    ><span class="algorithm-main"
                      ><strong>{{ item.label }}</strong
                      ><small>{{ item.id }} · {{ item.version }}</small></span
                    ><span class="algorithm-category">{{ item.category }}</span
                    ><span
                      class="algorithm-runtime"
                      :class="item.runtime_requirements.runtime_status?.status === 'ready' ? 'ready' : 'unavailable'"
                      >{{ item.runtime_requirements.runtime_status?.status === 'ready' ? '运行环境就绪' : '依赖待安装' }}</span
                    ><StatusTag :value="statusLabel[item.status] ?? item.status" />
                  </button></div
              ></a-spin>
            </div>
          </div>
          <aside class="algorithm-summary panel">
            <h3><SettingOutlined />管理规则</h3>
            <p>算法代码由服务端受信任处理器提供，页面只登记契约和版本，不直接执行上传脚本。</p>
            <div class="summary-rule"><CheckCircleOutlined /><span>发布前校验输入输出端口、参数 Schema 和处理器。</span></div>
            <div class="summary-rule"><CheckCircleOutlined /><span>工作流固定引用算法版本，升级不会隐式改变旧模型。</span></div>
            <div class="summary-rule"><CodeOutlined /><span>算法发布后才会出现在项目工作台的可拖拽资源中。</span></div>
          </aside>
        </section>
        <a-drawer v-model:open="drawerOpen" width="520" title="算法详情" @close="closeDetail"
          ><template v-if="selected"
            ><div class="detail-header">
              <div class="detail-icon"><AppstoreOutlined /></div>
              <div>
                <h2>{{ selected.label }}</h2>
                <p>{{ selected.id }} · {{ selected.version }}</p>
              </div>
            </div>
            <a-descriptions :column="1" bordered size="small"
              ><a-descriptions-item label="状态"><StatusTag :value="statusLabel[selected.status] ?? selected.status" /></a-descriptions-item
              ><a-descriptions-item label="分类">{{ selected.category }}</a-descriptions-item
              ><a-descriptions-item label="业务场景">{{ selected.scenario_tags?.join('、') || '通用空间分析' }}</a-descriptions-item
              ><a-descriptions-item label="运行能力"
                ><code>{{ selected.runtime_tool_name || selected.name }}</code></a-descriptions-item
              ><a-descriptions-item label="算法来源"
                ><span
                  >{{ selected.provider || 'python'
                  }}<template v-if="selected.source_algorithm_id"> · {{ selected.source_algorithm_id }}</template></span
                ></a-descriptions-item
              ><a-descriptions-item label="处理器"
                ><code>{{ selected.handler }}</code></a-descriptions-item
              ><a-descriptions-item label="执行后端">{{ selected.execution_backend }} / {{ selected.resource_class }}</a-descriptions-item
              ><a-descriptions-item label="输入端口">{{
                selected.input_ports.map((item) => `${item.name ?? '—'}:${item.data_type ?? 'Any'}`).join('、') || '无'
              }}</a-descriptions-item
              ><a-descriptions-item label="输出端口">{{
                selected.output_ports.map((item) => `${item.name ?? '—'}:${item.data_type ?? 'Any'}`).join('、') || '无'
              }}</a-descriptions-item
              ><a-descriptions-item label="契约指纹"
                ><code>{{ selected.schema_fingerprint }}</code></a-descriptions-item
              ></a-descriptions
            >
            <p class="detail-description">{{ selected.description }}</p>
            <div class="drawer-actions">
              <a-button v-if="selected.status !== 'published'" type="primary" :loading="saving" @click="toggleRelease(selected)"
                ><CheckCircleOutlined />发布版本</a-button
              ><a-button v-else danger :loading="saving" @click="toggleRelease(selected)"><CloseCircleOutlined />停用版本</a-button>
            </div></template
          ></a-drawer
        >
        <a-modal
          v-model:open="registerOpen"
          title="注册算法草稿"
          ok-text="保存草稿"
          cancel-text="取消"
          :confirm-loading="saving"
          @ok="submit"
          ><a-form layout="vertical"
            ><a-form-item label="算法名称" required><a-input v-model:value="form.name" placeholder="例如 vector.site_score" /></a-form-item
            ><a-form-item label="显示名称" required><a-input v-model:value="form.label" placeholder="例如 选址适宜性评分" /></a-form-item
            ><a-form-item label="描述"><a-textarea v-model:value="form.description" :rows="2" /></a-form-item
            ><a-form-item label="分类"><a-input v-model:value="form.category" /></a-form-item
            ><a-form-item label="运行能力绑定" required
              ><a-input v-model:value="form.runtime_tool_name" placeholder="例如 vector.buffer" /></a-form-item
            ><a-form-item label="业务场景标签"
              ><a-input v-model:value="form.scenario_tags" placeholder="通用空间分析,找矿预测" /></a-form-item
            ><a-form-item label="处理器"><a-input v-model:value="form.handler" placeholder="必须是已部署的受信任处理器" /></a-form-item
            ><a-form-item label="输入端口 JSON"><a-textarea v-model:value="form.input_ports" :rows="2" /></a-form-item
            ><a-form-item label="输出端口 JSON"><a-textarea v-model:value="form.output_ports" :rows="2" /></a-form-item
            ><a-form-item label="参数 Schema JSON"><a-textarea v-model:value="form.parameter_schema" :rows="3" /></a-form-item></a-form
        ></a-modal>
        <a-modal v-model:open="providerOpen" width="860" title="从QGIS Provider导入" :footer="null">
          <a-alert type="info" show-icon message="发现结果只会保存为不可执行的审核草稿；绑定受信任处理器并发布后才能进入工作流。" />
          <a-alert v-if="providerNotice" class="provider-notice" type="success" show-icon :message="providerNotice" />
          <div class="provider-toolbar">
            <a-input
              v-model:value="providerQuery"
              allow-clear
              placeholder="搜索QGIS算法，例如 contour、buffer"
              @press-enter="loadProviderAlgorithms"
            >
              <template #prefix><SearchOutlined /></template>
            </a-input>
            <a-button type="primary" :loading="providerLoading" @click="loadProviderAlgorithms">发现算法</a-button>
          </div>
          <div class="provider-layout">
            <div class="provider-results">
              <button
                v-for="item in providerItems"
                :key="item.source_algorithm_id"
                type="button"
                :class="['provider-row', { selected: providerSelected?.source_algorithm_id === item.source_algorithm_id }]"
                @click="selectProviderAlgorithm(item)"
              >
                <strong>{{ item.label }}</strong
                ><small>{{ item.source_algorithm_id }}</small>
              </button>
              <a-empty v-if="!providerItems.length && !providerLoading" description="暂无发现结果" />
            </div>
            <a-spin :spinning="providerLoading">
              <div v-if="providerSelected" class="provider-detail">
                <h3>{{ providerSelected.label }}</h3>
                <code>{{ providerSelected.source_algorithm_id }}</code>
                <p>{{ providerSelected.description || 'Provider未提供算法说明。' }}</p>
                <a-descriptions :column="1" bordered size="small">
                  <a-descriptions-item label="版本">{{ providerSelected.provider_version || '未知' }}</a-descriptions-item>
                  <a-descriptions-item label="输入端口">
                    {{ providerSelected.input_ports.map((item) => `${item.name}:${item.data_type}`).join('、') || '无' }}
                  </a-descriptions-item>
                  <a-descriptions-item label="输出端口">
                    {{ providerSelected.output_ports.map((item) => `${item.name}:${item.data_type}`).join('、') || '无' }}
                  </a-descriptions-item>
                  <a-descriptions-item label="参数数量">
                    {{ providerParameterCount(providerSelected) }}
                  </a-descriptions-item>
                </a-descriptions>
                <a-button class="provider-save" type="primary" :loading="providerLoading" @click="saveProviderDraft">
                  保存为待审核草稿
                </a-button>
              </div>
              <a-empty v-else description="选择一个算法查看契约" />
            </a-spin>
          </div>
        </a-modal>
      </div>
    </div>
  </AppLayout>
</template>

<style scoped lang="scss">
.algorithms-page {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  max-width: 1280px;
  margin: 0 auto;
}
.algorithms-viewport {
  height: 100%;
  overflow: hidden;
  padding: var(--q-space-6) clamp(var(--q-page-gutter-compact), 4vw, var(--q-page-gutter)) 16px;
}
.algorithm-toolbar {
  display: flex;
  flex: 0 0 auto;
  gap: 10px;
  align-items: center;
  margin-bottom: 18px;
  padding: 12px;
}
.algorithm-toolbar .ant-input-affix-wrapper {
  width: min(420px, 100%);
}
.algorithm-layout {
  display: grid;
  flex: 1 1 auto;
  min-height: 0;
  grid-template-columns: minmax(0, 1fr) 300px;
  gap: 18px;
  align-items: stretch;
}
.algorithm-table,
.algorithm-summary {
  padding: 18px;
}
.algorithm-table {
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
}
.algorithm-summary {
  align-self: start;
}
.algorithm-list-scroll {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
}
.table-heading {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: baseline;
  margin-bottom: 14px;
  border-bottom: 1px solid var(--q-border);
  padding-bottom: 12px;
}
.table-heading strong {
  font-size: 16px;
  color: var(--q-text-primary);
}
.table-heading span {
  margin-left: 10px;
  color: var(--q-text-tertiary);
  font-size: 12px;
}
.table-heading small {
  color: var(--q-text-tertiary);
}
.algorithm-row {
  display: grid;
  grid-template-columns: 34px minmax(170px, 1fr) 90px 110px auto;
  align-items: center;
  width: 100%;
  gap: 12px;
  padding: 13px 8px;
  border: 0;
  border-bottom: 1px solid var(--q-border);
  background: transparent;
  text-align: left;
  cursor: pointer;
}
.algorithm-row:hover {
  background: var(--q-surface-muted);
}
.algorithm-mark,
.detail-icon {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 8px;
  color: var(--q-primary);
  background: var(--q-primary-soft);
}
.algorithm-main {
  display: grid;
  gap: 4px;
}
.algorithm-main strong {
  color: var(--q-text-primary);
}
.algorithm-main small,
.algorithm-category {
  color: var(--q-text-secondary);
  font-size: 12px;
}
.algorithm-runtime {
  font-size: 12px;
}
.algorithm-runtime.ready {
  color: var(--q-success);
}
.algorithm-runtime.unavailable {
  color: var(--q-warning);
}
.empty-state {
  padding: 60px 20px;
  color: var(--q-text-tertiary);
  text-align: center;
}
.algorithm-summary h3 {
  display: flex;
  gap: 8px;
  align-items: center;
  margin: 0 0 12px;
}
.algorithm-summary p,
.summary-rule {
  color: var(--q-text-secondary);
  font-size: 13px;
  line-height: 1.6;
}
.summary-rule {
  display: flex;
  gap: 8px;
  margin: 12px 0;
}
.summary-rule .anticon {
  color: var(--q-success);
  margin-top: 3px;
}
.detail-header {
  display: flex;
  gap: 12px;
  align-items: center;
  margin-bottom: 20px;
}
.detail-header h2 {
  margin: 0;
}
.detail-header p {
  margin: 5px 0 0;
  color: var(--q-text-tertiary);
}
.detail-description {
  margin: 18px 0;
  color: var(--q-text-secondary);
  line-height: 1.7;
}
.drawer-actions {
  display: flex;
  justify-content: flex-end;
}
.provider-notice {
  margin-top: 12px;
}
.provider-toolbar {
  display: flex;
  gap: 10px;
  margin: 16px 0;
}
.provider-layout {
  display: grid;
  grid-template-columns: minmax(240px, 0.8fr) minmax(360px, 1.2fr);
  min-height: 420px;
  gap: 16px;
}
.provider-results {
  max-height: 460px;
  overflow-y: auto;
  border: 1px solid var(--q-border);
  border-radius: 8px;
}
.provider-row {
  display: grid;
  width: 100%;
  gap: 4px;
  padding: 11px 12px;
  border: 0;
  border-bottom: 1px solid var(--q-border);
  background: transparent;
  text-align: left;
  cursor: pointer;
}
.provider-row:hover,
.provider-row.selected {
  background: var(--q-primary-soft);
}
.provider-row small,
.provider-detail p {
  color: var(--q-text-secondary);
}
.provider-detail h3 {
  margin-bottom: 4px;
}
.provider-detail p {
  margin: 14px 0;
}
.provider-save {
  float: right;
  margin-top: 16px;
}
@media (max-width: 900px) {
  .algorithm-layout {
    grid-template-columns: 1fr;
  }
  .algorithm-summary {
    display: none;
  }
}
@media (max-width: 700px) {
  .algorithm-toolbar {
    flex-wrap: wrap;
  }
  .algorithm-toolbar .ant-input-affix-wrapper {
    width: 100%;
  }
  .algorithm-row {
    grid-template-columns: 34px minmax(0, 1fr) auto;
  }
  .algorithm-category,
  .algorithm-runtime {
    display: none;
  }
}
</style>
