<script setup>
import { computed, ref } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'

/**
 * V1.4.2：导入预览弹层。
 * 支持导入别人导出的一个或多个直播间；与本地同名时，逐条让用户选「覆盖」或「重命名新建」，
 * 默认重命名新建（最安全），并支持一键全部覆盖 / 全部重命名。
 */
const store = useAppStore()
const submitting = ref(false)
const choiceAll = ref('')

const items = computed(() => store.liveImportItems)
const selectedCount = computed(() => items.value.filter((it) => it.selected).length)
const conflictCount = computed(() => items.value.filter((it) => it.conflictId).length)

function toggleAll(event) {
  const checked = event.target.checked
  items.value.forEach((it) => { it.selected = checked })
}
function setMode(it, mode) { it.mode = mode }
function applyAll(mode) {
  choiceAll.value = mode
  items.value.filter((it) => it.conflictId).forEach((it) => { it.mode = mode })
}
function close() {
  if (submitting.value) return
  store.liveImportOpen = false
}

async function confirm() {
  const chosen = items.value.filter((it) => it.selected)
  if (!chosen.length) return
  submitting.value = true
  const payload = chosen.map((it) => ({
    ...it.data,
    mode: it.conflictId && it.mode === 'overwrite' ? 'overwrite' : 'create',
    target_id: it.conflictId || undefined,
  }))
  const result = await store.importLiveRooms(payload)
  submitting.value = false
  if (result) {
    store.liveImportOpen = false
    store.liveImportItems = []
  }
}
</script>

<template>
  <div v-if="store.liveImportOpen" class="live-modal-mask" @click.self="close">
    <div class="live-modal live-modal-import">
      <h3>导入直播间</h3>
      <p class="live-import-sub">
        {{ store.liveImportFileName || '导入文件' }} · 共 {{ items.length }} 个
        <span v-if="conflictCount">，其中 {{ conflictCount }} 个与本地同名</span>
      </p>

      <div v-if="conflictCount" class="live-import-bulk">
        <span>同名处理：</span>
        <button :class="{ 'is-on': choiceAll === 'overwrite' }" @click="applyAll('overwrite')">全部覆盖</button>
        <button :class="{ 'is-on': choiceAll === 'rename' }" @click="applyAll('rename')">全部重命名</button>
      </div>

      <label class="live-import-all">
        <input type="checkbox" :checked="selectedCount === items.length" @change="toggleAll" />
        <span>全选（已选 {{ selectedCount }} / {{ items.length }}）</span>
      </label>

      <div class="live-import-list">
        <div v-for="it in items" :key="it.key" class="live-import-item" :class="{ 'is-off': !it.selected }">
          <label class="live-import-check">
            <input v-model="it.selected" type="checkbox" />
          </label>
          <span class="live-import-avatar">{{ it.data.avatar || '🎙️' }}</span>
          <div class="live-import-main">
            <div class="live-import-name">
              <b>{{ it.data.name }}</b>
              <span v-if="it.conflictId" class="live-import-tag">与本地同名</span>
            </div>
            <p>{{ it.data.host_name }} · {{ it.data.title || it.data.topic || '未填标题' }}</p>
            <p v-if="it.data.synopsis" class="live-import-synopsis">{{ it.data.synopsis }}</p>
            <div v-if="it.conflictId" class="live-import-modes">
              <label :class="{ 'is-on': it.mode === 'rename' }">
                <input type="radio" :checked="it.mode === 'rename'" @change="setMode(it, 'rename')" />
                重命名新建
              </label>
              <label :class="{ 'is-on': it.mode === 'overwrite' }">
                <input type="radio" :checked="it.mode === 'overwrite'" @change="setMode(it, 'overwrite')" />
                覆盖本地「{{ it.conflictName }}」
              </label>
            </div>
          </div>
        </div>
      </div>

      <div class="live-modal-actions">
        <button class="live-modal-cancel" @click="close">取消</button>
        <button class="live-modal-primary" :disabled="submitting || !selectedCount" @click="confirm">
          {{ submitting ? '导入中…' : `导入选中 ${selectedCount} 个` }}
        </button>
      </div>
    </div>
  </div>
</template>
