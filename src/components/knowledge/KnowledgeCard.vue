<script setup lang="ts">
import type { KnowledgeBase } from '@/types'
defineProps<{ knowledge: KnowledgeBase; selected: boolean }>()
const emit = defineEmits<{ select: [] }>()
</script>

<template>
  <button class="knowledge-card panel" :class="{ selected }" type="button" @click="emit('select')">
    <div class="card-head"><span class="knowledge-icon">▤</span><StatusTag :value="knowledge.status" /></div>
    <h3>{{ knowledge.name }}</h3>
    <p>{{ knowledge.description }}</p>
    <div class="card-stats">
      <span
        >文档 <b>{{ knowledge.documents }}</b></span
      ><span
        >Chunk <b>{{ knowledge.chunks.toLocaleString() }}</b></span
      >
    </div>
    <small>更新于 {{ knowledge.updatedAt }}</small>
  </button>
</template>

<script lang="ts">
import StatusTag from '@/components/common/StatusTag.vue'
export default { components: { StatusTag } }
</script>

<style scoped lang="scss">
.knowledge-card {
  width: 100%;
  padding: 16px;
  border: 1px solid var(--q-border);
  text-align: left;
  cursor: pointer;
}
.knowledge-card:hover,
.knowledge-card.selected {
  border-color: var(--q-primary);
}
.card-head,
.card-stats {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.knowledge-icon {
  display: grid;
  width: 36px;
  height: 36px;
  place-items: center;
  border-radius: 9px;
  color: #72adf6;
  background: rgba(47, 128, 237, 0.16);
  font-size: 21px;
}
.knowledge-card h3 {
  margin: 16px 0 6px;
  color: #e8f2fe;
  font-size: 14px;
}
.knowledge-card p {
  height: 38px;
  margin: 0;
  overflow: hidden;
  color: #88a4c1;
  font-size: 11px;
  line-height: 1.7;
}
.card-stats {
  justify-content: flex-start;
  gap: 18px;
  margin: 16px 0;
  color: #7291b2;
  font-size: 11px;
}
.card-stats b {
  color: #c8dced;
  font-weight: 500;
}
.knowledge-card > small {
  color: #6987a8;
  font-size: 10px;
}
</style>
