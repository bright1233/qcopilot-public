<script setup lang="ts">
import { LinkOutlined } from '@ant-design/icons-vue'
import type { RagAnswerPayload } from '@/types'
import { computed, ref } from 'vue'
const props = defineProps<{ payload: RagAnswerPayload }>()
const emit = defineEmits<{ viewSources: [] }>()
const showAll = ref(false)
const visibleSources = computed(() => (showAll.value ? props.payload.sources : props.payload.sources.slice(0, 3)))
</script>

<template>
  <div class="rag-card">
    <div class="rag-head">
      <span class="rag-icon">⌘</span>
      <div>
        <strong>{{ payload.title }}</strong
        ><small>基于项目知识库检索回答</small>
      </div>
    </div>
    <p :class="{ 'no-evidence': payload.noEvidence }">{{ payload.answer }}</p>
    <div v-if="payload.noEvidence" class="no-evidence-notice">当前回答没有可引用的知识库证据，请补充资料或换一个更明确的问题。</div>
    <div class="citation-head">
      <span>参考依据（{{ payload.sources.length }}）</span
      ><button type="button" class="citation-link" @click="showAll = !showAll">
        {{ showAll ? '收起引用' : '查看全部引用' }} <LinkOutlined />
      </button>
    </div>
    <div v-for="(source, index) in visibleSources" :key="`${source.title}-${index}`" class="citation-row">
      <b>{{ index + 1 }}</b>
      <div>
        <strong>{{ source.title }}</strong
        ><small>{{ source.knowledgeBase }} · {{ source.chunk }} · {{ source.page }}</small>
      </div>
    </div>
    <a-button v-if="payload.sources.length" size="small" @click="emit('viewSources')">打开知识库查看来源</a-button>
  </div>
</template>

<style scoped lang="scss">
.rag-card {
  margin: 0 0 14px 32px;
  padding: 12px;
  border: 1px solid var(--q-border-strong);
  border-radius: 8px;
  background: var(--q-bg-surface-soft);
}
.rag-head {
  display: flex;
  align-items: center;
  gap: 9px;
}
.rag-icon {
  display: grid;
  width: 28px;
  height: 28px;
  place-items: center;
  border-radius: 7px;
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
  font-size: 17px;
}
.rag-head div {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.rag-head strong {
  color: var(--q-text-primary);
  font-size: 13px;
}
.rag-head small {
  color: var(--q-text-muted);
  font-size: 10px;
}
.rag-card > p {
  margin: 12px 0;
  color: var(--q-text-secondary);
  font-size: 12px;
  line-height: 1.8;
}
.rag-card > p.no-evidence {
  color: var(--q-warning);
}
.no-evidence-notice {
  margin: -4px 0 10px;
  padding: 7px 8px;
  border-left: 3px solid var(--q-warning);
  color: var(--q-text-secondary);
  background: var(--q-warning-bg);
  font-size: 10px;
}
.citation-head {
  display: flex;
  justify-content: space-between;
  padding: 9px 0;
  border-top: 1px solid var(--q-border);
  color: var(--q-text-secondary);
  font-size: 11px;
}
.citation-head a {
  color: var(--q-primary-hover);
}
.citation-row {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 8px;
  border-top: 1px solid var(--q-border);
}
.citation-row > b {
  display: grid;
  width: 18px;
  height: 18px;
  place-items: center;
  border-radius: 3px;
  color: var(--q-text-on-primary);
  background: var(--q-primary);
  font-size: 10px;
}
.citation-row > .anticon {
  color: var(--q-primary-hover);
}
.citation-row div {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 3px;
}
.citation-row strong {
  overflow: hidden;
  color: var(--q-text-primary);
  font-size: 10px;
  font-weight: 400;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.citation-row small {
  color: var(--q-text-muted);
  font-size: 9px;
}
.citation-row .ant-btn {
  padding: 0 5px;
  font-size: 9px;
}
</style>
