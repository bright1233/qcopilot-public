<script setup lang="ts">
import { CheckOutlined, EyeOutlined, NodeIndexOutlined } from '@ant-design/icons-vue'
import { computed } from 'vue'
import type { WorkflowPlanPayload } from '@/types'
const props = withDefaults(defineProps<{ payload: WorkflowPlanPayload; compact?: boolean }>(), { compact: false })
const compactSummary = computed(
  () => props.payload.summary?.trim() || props.payload.planningGoal?.trim() || `已规划 ${props.payload.steps.length} 个处理步骤`,
)
const emit = defineEmits<{
  confirm: []
  execute: [payload: WorkflowPlanPayload]
  view: [payload: WorkflowPlanPayload]
  edit: [payload: WorkflowPlanPayload]
  selectCandidate: [workflowId: string]
  cancel: []
}>()
</script>

<template>
  <div v-if="compact" class="plan-card compact-plan-card">
    <div class="plan-head">
      <span class="plan-icon"><NodeIndexOutlined /></span>
      <div class="compact-plan-title">
        <strong>{{ payload.title }}</strong>
        <small>{{ payload.definitionStatus === 'ready' ? '空间分析工作流 · 待确认' : '空间分析计划 · 需要补充信息' }}</small>
      </div>
      <span v-if="payload.planningSource" class="plan-source" :class="payload.planningSource">
        {{ payload.planningSource === 'reused' ? '复用' : '新规划' }}
      </span>
    </div>
    <p class="compact-plan-summary">{{ compactSummary }}</p>
    <div v-if="payload.candidateWorkflows?.length && payload.planningStatus === 'ambiguous'" class="plan-candidates compact-candidates">
      <span>请选择一个可用工作流：</span>
      <button
        v-for="candidate in payload.candidateWorkflows"
        :key="`${candidate.workflowId}@${candidate.version}`"
        type="button"
        class="candidate"
        :title="candidate.reasons.join('；')"
        @click="emit('selectCandidate', candidate.workflowId)"
      >
        <span>{{ candidate.name }} · v{{ candidate.version }}</span>
        <small>{{ candidate.usable ? '可直接复用' : '需要补充输入' }}</small>
      </button>
    </div>
    <div class="compact-plan-actions">
      <span>{{
        payload.definitionStatus === 'ready' ? `预计 ${payload.estimatedTime}` : payload.planningMessage || '请先补充图层或参数'
      }}</span>
      <a-button
        type="primary"
        size="small"
        @click="payload.definitionStatus === 'ready' ? emit('execute', payload) : emit('view', payload)"
      >
        <CheckOutlined />{{ payload.definitionStatus === 'ready' ? '确认执行' : '补充工作流' }}
      </a-button>
    </div>
  </div>
  <div v-else class="plan-card">
    <div class="plan-head">
      <span class="plan-icon"><NodeIndexOutlined /></span>
      <div>
        <strong>{{ payload.title }}</strong
        ><small>{{ payload.definitionStatus === 'ready' ? '已生成可执行空间分析工作流' : '已生成空间分析任务计划，等待工作流定义' }}</small>
      </div>
      <span v-if="payload.planningSource" class="plan-source" :class="payload.planningSource">
        {{ payload.planningSource === 'reused' ? '匹配已有工作流' : 'AI 新规划' }}
      </span>
    </div>
    <div v-if="payload.planningAuditId || payload.repairAttempts" class="plan-trace">
      <span v-if="payload.planningAuditId">规划审计 {{ payload.planningAuditId }}</span>
      <span v-if="payload.repairAttempts">结构修复 {{ payload.repairAttempts }} 次</span>
    </div>
    <div v-if="payload.planningMessage" class="plan-message">{{ payload.planningMessage }}</div>
    <div v-if="payload.candidateWorkflows?.length && payload.planningStatus === 'ambiguous'" class="plan-candidates">
      <span>可选工作流：</span>
      <button
        v-for="candidate in payload.candidateWorkflows"
        :key="`${candidate.workflowId}@${candidate.version}`"
        type="button"
        class="candidate"
        :title="candidate.reasons.join('；')"
        @click="emit('selectCandidate', candidate.workflowId)"
      >
        <span>{{ candidate.name }} · v{{ candidate.version }}</span
        ><small>{{
          candidate.usable
            ? '可直接复用'
            : candidate.missingOperations?.length
              ? '缺少：' + candidate.missingOperations.join('、')
              : '需补充输入'
        }}</small>
      </button>
    </div>
    <div v-if="payload.definitionStatus !== 'ready'" class="plan-notice">
      {{
        payload.planningStatus === 'ambiguous'
          ? '检测到多个可复用工作流，请在工作流管理中选择后继续。'
          : payload.planningStatus === 'unsupported'
            ? '当前工具目录无法完成该目标，请补充条件或手工编排。'
            : '当前规划仍缺少可执行输入，补充图层或参数后才能运行。'
      }}
    </div>
    <div class="plan-body">
      <div class="plan-steps">
        <div v-for="step in payload.steps" :key="step.index" class="plan-step">
          <b>{{ step.index }}</b>
          <div>
            <strong>{{ step.label }}</strong
            ><small>{{ step.detail }}</small>
          </div>
        </div>
      </div>
      <div class="plan-preview">
        <span>工作流预览</span>
        <div class="mini-flow"><i v-for="step in payload.steps" :key="step.index" /></div>
        <small>预计耗时 {{ payload.estimatedTime }}</small>
      </div>
    </div>
    <div class="plan-actions">
      <a-button type="primary" @click="payload.definitionStatus === 'ready' ? emit('execute', payload) : emit('confirm')"
        ><CheckOutlined />{{ payload.definitionStatus === 'ready' ? '确认执行' : '确认生成工作流' }}</a-button
      ><a-button @click="emit('view', payload)"><EyeOutlined />在工作台打开</a-button><a-button @click="emit('cancel')">取消</a-button>
    </div>
  </div>
</template>

<style scoped lang="scss">
.plan-card {
  margin: 0 0 14px 32px;
  padding: 12px;
  border: 1px solid var(--q-border-strong);
  border-radius: 8px;
  background: var(--q-bg-surface-soft);
}
.compact-plan-card {
  margin: 0;
  padding: 10px;
  border-color: var(--q-border);
  background: var(--q-bg-surface);
}
.compact-plan-title {
  min-width: 0;
  flex: 1;
}
.compact-plan-title strong,
.compact-plan-title small {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.compact-plan-summary {
  margin: 8px 0 0;
  color: var(--q-text-secondary);
  font-size: 11px;
  line-height: 1.5;
}
.compact-candidates {
  display: grid;
}
.compact-plan-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 9px;
  padding-top: 8px;
  border-top: 1px solid var(--q-border);
}
.compact-plan-actions > span {
  min-width: 0;
  overflow: hidden;
  color: var(--q-text-muted);
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.compact-plan-actions .ant-btn {
  flex: 0 0 auto;
}
.plan-head {
  display: flex;
  align-items: center;
  gap: 9px;
}
.plan-icon {
  display: grid;
  width: 29px;
  height: 29px;
  place-items: center;
  border-radius: 7px;
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
}
.plan-head div {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.plan-head strong {
  color: var(--q-text-primary);
  font-size: 13px;
}
.plan-head small {
  color: var(--q-text-muted);
  font-size: 10px;
}
.plan-source {
  margin-left: auto;
  padding: 3px 7px;
  border-radius: 10px;
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
  font-size: 10px;
}
.plan-source.generated {
  color: var(--q-warning);
  background: var(--q-warning-bg);
}
.plan-message,
.plan-candidates {
  margin-top: 8px;
  color: var(--q-text-secondary);
  font-size: 10px;
  line-height: 1.5;
}
.plan-trace {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 6px;
  color: var(--q-text-muted);
  font-size: 9px;
}
.plan-candidates {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.candidate {
  cursor: pointer;
  padding: 2px 6px;
  border: 1px solid var(--q-border);
  border-radius: 4px;
  color: var(--q-primary-hover);
  background: var(--q-bg-surface);
  font: inherit;
  text-align: left;
}
.candidate:hover {
  border-color: var(--q-primary-hover);
  background: var(--q-info-bg);
}
.candidate small {
  display: block;
  color: var(--q-text-muted);
  font-size: 9px;
}
.plan-body {
  display: grid;
  grid-template-columns: 1.4fr 0.8fr;
  gap: 10px;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--q-border);
}
.plan-notice {
  margin-top: 9px;
  padding: 7px 8px;
  border-left: 3px solid var(--q-warning);
  color: var(--q-text-secondary);
  background: var(--q-warning-bg);
  font-size: 10px;
  line-height: 1.5;
}
.plan-steps {
  display: grid;
  gap: 7px;
}
.plan-step {
  display: flex;
  align-items: center;
  gap: 7px;
}
.plan-step > b {
  display: grid;
  width: 19px;
  height: 19px;
  place-items: center;
  border-radius: 50%;
  color: var(--q-text-on-primary);
  background: var(--q-primary);
  font-size: 10px;
}
.plan-step div {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.plan-step strong {
  color: var(--q-text-primary);
  font-size: 10px;
  font-weight: 500;
}
.plan-step small {
  color: var(--q-text-muted);
  font-size: 9px;
}
.plan-preview {
  padding: 10px;
  border: 1px solid var(--q-border);
  border-radius: 6px;
  color: var(--q-text-secondary);
  font-size: 10px;
}
.mini-flow {
  display: flex;
  align-items: center;
  gap: 2px;
  margin: 14px 0;
}
.mini-flow i {
  width: 28px;
  height: 12px;
  border: 1px solid var(--q-primary-hover);
  border-radius: 3px;
  background: var(--q-info-bg);
}
.mini-flow i:not(:last-child)::after {
  display: inline-block;
  margin-left: 30px;
  color: var(--q-primary-hover);
  content: '›';
  transform: translateY(-3px);
}
.plan-preview small {
  color: var(--q-text-muted);
}
.plan-actions {
  display: flex;
  gap: 6px;
  margin-top: 12px;
}
.plan-actions .ant-btn {
  font-size: 10px;
}
</style>
