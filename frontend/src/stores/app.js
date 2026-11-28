import { defineStore } from 'pinia'
import { ref } from 'vue'

/** 全局应用状态（M0 只放服务状态，M1 起扩展会话 / 锁 / 流式状态）。 */
export const useAppStore = defineStore('app', () => {
  const status = ref('unknown')
  const version = ref('')
  const error = ref('')

  return { status, version, error }
})
