<script setup>
import { onMounted } from 'vue'
import { fetchStatus } from '../api'
import { useAppStore } from '../stores'

const store = useAppStore()

onMounted(async () => {
  try {
    const res = await fetchStatus()
    store.status = res?.data?.status ?? 'unknown'
    store.version = res?.data?.version ?? ''
    store.error = ''
  } catch {
    store.status = 'offline'
    store.error = '后端未就绪，请先运行 start_backend.bat'
  }
})
</script>

<template>
  <section class="hero">
    <h2>脚手架已就绪</h2>
    <p class="lead">阶段 0（M0）：后端框架、SQLite 四表、Vite 工程、代理与静态托管已打通。</p>

    <div class="status-card">
      <div class="status-row">
        <span>服务状态</span>
        <strong :class="['pill', store.status]">{{ store.status }}</strong>
      </div>
      <div class="status-row muted">
        <span>版本</span><span>{{ store.version || '—' }}</span>
      </div>
      <div class="status-row muted">
        <span>接口</span><span>GET /api/v1/status</span>
      </div>
    </div>

    <p v-if="store.error" class="hint">{{ store.error }}</p>
  </section>
</template>
