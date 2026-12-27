<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

export type WorkflowContextTarget = 'node' | 'pane' | 'edge'
export type WorkflowCommand =
  | 'open-node'
  | 'execute-node'
  | 'rename-node'
  | 'toggle-node'
  | 'copy'
  | 'cut'
  | 'paste'
  | 'duplicate'
  | 'disconnect-input'
  | 'disconnect-output'
  | 'delete'
  | 'toggle-edge'
  | 'delete-edge'
  | 'select-all'
  | 'clear-selection'
  | 'tidy'
  | 'fit-view'
  | 'undo'
  | 'redo'

interface MenuItem {
  command?: WorkflowCommand
  label?: string
  shortcut?: string
  danger?: boolean
  disabled?: boolean
  separator?: boolean
}

const props = defineProps<{
  visible: boolean
  x: number
  y: number
  target: WorkflowContextTarget
  nodeDisabled?: boolean
  selectionCount?: number
  canPaste?: boolean
  canUndo?: boolean
  canRedo?: boolean
}>()
const emit = defineEmits<{ close: []; command: [command: WorkflowCommand] }>()
const menu = ref<HTMLElement | null>(null)
const position = ref({ x: 0, y: 0 })

const items = computed<MenuItem[]>(() => {
  if (props.target === 'node') {
    return [
      { command: 'open-node', label: '打开节点', shortcut: 'Enter' },
      { command: 'execute-node', label: '执行到此节点' },
      { command: 'rename-node', label: '重命名', shortcut: 'F2' },
      { command: 'toggle-node', label: props.nodeDisabled ? '启用节点' : '停用节点' },
      { separator: true },
      { command: 'copy', label: '复制', shortcut: 'Ctrl+C' },
      { command: 'cut', label: '剪切', shortcut: 'Ctrl+X' },
      { command: 'duplicate', label: '创建副本', shortcut: 'Ctrl+D' },
      { separator: true },
      { command: 'disconnect-input', label: '断开输入连接' },
      { command: 'disconnect-output', label: '断开输出连接' },
      {
        command: 'delete',
        label: props.selectionCount && props.selectionCount > 1 ? `删除 ${props.selectionCount} 个节点` : '删除节点',
        shortcut: 'Delete',
        danger: true,
      },
    ]
  }
  if (props.target === 'edge') {
    return [
      { command: 'toggle-edge', label: '启用 / 停用连接' },
      { command: 'delete-edge', label: '删除连接', shortcut: 'Delete', danger: true },
    ]
  }
  return [
    { command: 'paste', label: '粘贴', shortcut: 'Ctrl+V', disabled: !props.canPaste },
    { command: 'select-all', label: '全选节点', shortcut: 'Ctrl+A' },
    { command: 'clear-selection', label: '清除选择', shortcut: 'Esc' },
    { separator: true },
    { command: 'tidy', label: '整理节点布局' },
    { command: 'fit-view', label: '适应画布', shortcut: 'F' },
    { separator: true },
    { command: 'undo', label: '撤销', shortcut: 'Ctrl+Z', disabled: !props.canUndo },
    { command: 'redo', label: '重做', shortcut: 'Ctrl+Shift+Z', disabled: !props.canRedo },
  ]
})

const place = async (): Promise<void> => {
  await nextTick()
  if (!menu.value) return
  const rect = menu.value.getBoundingClientRect()
  position.value = {
    x: Math.max(8, Math.min(props.x, window.innerWidth - rect.width - 8)),
    y: Math.max(8, Math.min(props.y, window.innerHeight - rect.height - 8)),
  }
}
const choose = (item: MenuItem): void => {
  if (!item.command || item.disabled) return
  emit('command', item.command)
  emit('close')
}
const closeFromOutside = (event: PointerEvent): void => {
  if (props.visible && !menu.value?.contains(event.target as HTMLElement)) emit('close')
}
const closeOnEscape = (event: KeyboardEvent): void => {
  if (props.visible && event.key === 'Escape') emit('close')
}
watch(
  () => [props.visible, props.x, props.y],
  () => props.visible && void place(),
)
onMounted(() => {
  window.addEventListener('pointerdown', closeFromOutside, true)
  window.addEventListener('keydown', closeOnEscape)
  window.addEventListener('resize', place)
})
onBeforeUnmount(() => {
  window.removeEventListener('pointerdown', closeFromOutside, true)
  window.removeEventListener('keydown', closeOnEscape)
  window.removeEventListener('resize', place)
})
</script>

<template>
  <Teleport to="body">
    <div
      v-if="visible"
      ref="menu"
      class="workflow-context-menu"
      role="menu"
      :style="{ left: `${position.x}px`, top: `${position.y}px` }"
      @contextmenu.prevent
    >
      <template v-for="(item, index) in items" :key="item.command ?? `separator-${index}`">
        <div v-if="item.separator" class="menu-separator" />
        <button v-else type="button" role="menuitem" :class="{ danger: item.danger }" :disabled="item.disabled" @click="choose(item)">
          <span>{{ item.label }}</span
          ><kbd v-if="item.shortcut">{{ item.shortcut }}</kbd>
        </button>
      </template>
    </div>
  </Teleport>
</template>

<style scoped lang="scss">
.workflow-context-menu {
  position: fixed;
  z-index: 2500;
  width: 218px;
  padding: 6px;
  border: 1px solid var(--q-border);
  border-radius: 10px;
  color: var(--q-text-body);
  background: var(--q-bg-surface-raised);
  box-shadow: var(--q-shadow-lg);
}
.workflow-context-menu button {
  display: flex;
  width: 100%;
  min-height: 32px;
  align-items: center;
  justify-content: space-between;
  padding: 5px 9px;
  border: 0;
  border-radius: 6px;
  color: inherit;
  background: transparent;
  font-size: 12px;
  text-align: left;
  cursor: pointer;
}
.workflow-context-menu button:hover:not(:disabled) {
  background: var(--q-control-hover);
}
.workflow-context-menu button.danger {
  color: var(--q-danger);
}
.workflow-context-menu button:disabled {
  opacity: 0.42;
  cursor: not-allowed;
}
.workflow-context-menu kbd {
  color: var(--q-text-muted);
  font-family: inherit;
  font-size: 10px;
}
.menu-separator {
  height: 1px;
  margin: 5px 4px;
  background: var(--q-border);
}
</style>
