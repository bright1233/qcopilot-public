import { defineStore } from 'pinia'
import type { Task } from '@/types'

export const useTaskStore = defineStore('task', {
  state: () => ({
    tasks: [] as Task[],
  }),
  getters: {
    runningCount: (state): number => state.tasks.filter((task) => task.status === 'running').length,
    waitingCount: (state): number => state.tasks.filter((task) => task.status === 'waiting_user' || task.status === 'pending').length,
    completedCount: (state): number => state.tasks.filter((task) => task.status === 'completed').length,
    failedCount: (state): number => state.tasks.filter((task) => task.status === 'failed').length,
  },
  actions: {
    upsert(task: Task): void {
      const index = this.tasks.findIndex((item) => item.id === task.id)
      if (index >= 0) this.tasks[index] = task
      else this.tasks.unshift(task)
    },
    patch(id: string, changes: Partial<Task>): void {
      const index = this.tasks.findIndex((item) => item.id === id)
      if (index >= 0) this.tasks[index] = { ...this.tasks[index], ...changes }
    },
  },
})
