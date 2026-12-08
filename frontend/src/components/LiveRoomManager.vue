<script setup>
import { computed, ref, watch } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'

/**
 * V1.4.2：导出 / 管理弹层。
 * 勾选一个或多个本地直播间导出成 JSON；自定义直播间可在这里删除（内置只能改不能删）。
 */
const store = useAppStore()
const selected = ref([])
const busy = ref(false)

watch(() => store.liveManagerOpen, async (open) => {
  if (!open) return
  await store.loadAllLiveRooms()
  selected.value = store.liveAllRooms.map((room) => room.id) // 默认全选
})

const allSelected = computed(() => store.liveAllRooms.length > 0
  && selected.value.length === store.liveAllRooms.length)

function toggleAll(event) {
  selected.value = event.target.checked ? store.liveAllRooms.map((room) => room.id) : []
}

function filename() {
  const now = new Date()
  const pad = (n) => String(n).padStart(2, '0')
  return `chatbuddy-live-rooms-${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}`
    + `-${pad(now.getHours())}${pad(now.getMinutes())}.json`
}

async function doExport() {
  if (!selected.value.length) return
  busy.value = true
  const data = await store.exportLiveRooms(selected.value)
  busy.value = false
  if (!data) return
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename()
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 2000)
  store.showNotice(`已导出 ${data.count} 个直播间`)
  store.liveManagerOpen = false
}

async function remove(room) {
  if (!window.confirm(`确定删除「${room.name}」？该直播间的聊天记录会一起删除，且不可恢复。`)) return
  busy.value = true
  const ok = await store.deleteLiveRoom(room.id)
  busy.value = false
  if (ok) selected.value = selected.value.filter((id) => id !== room.id)
}
</script>

<template>
  <div v-if="store.liveManagerOpen" class="live-modal-mask" @click.self="store.liveManagerOpen = false">
    <div class="live-modal live-modal-manager">
      <h3>导出直播间</h3>
      <p class="live-import-sub">勾选要导出的直播间，导出为 JSON 文件，别人可以在「导入」里还原。聊天记录不会导出。</p>

      <label class="live-import-all">
        <input type="checkbox" :checked="allSelected" @change="toggleAll" />
        <span>全选（已选 {{ selected.length }} / {{ store.liveAllRooms.length }}）</span>
      </label>

      <div class="live-manager-list">
        <div v-for="room in store.liveAllRooms" :key="room.id" class="live-manager-item">
          <label class="live-import-check">
            <input v-model="selected" type="checkbox" :value="room.id" />
          </label>
          <span class="live-import-avatar">{{ room.avatar }}</span>
          <div class="live-manager-main">
            <div class="live-import-name">
              <b>{{ room.name }}</b>
              <span class="live-import-tag" :class="{ 'is-custom': !room.is_builtin }">
                {{ room.is_builtin ? '内置' : '自定义' }}
              </span>
            </div>
            <p>{{ room.host_name }} · {{ room.title || room.topic || '未填标题' }}</p>
          </div>
          <button
            v-if="!room.is_builtin"
            class="live-manager-del"
            title="删除这个直播间"
            :disabled="busy"
            @click="remove(room)"
          >
            <Icon name="trash" :size="15" />
          </button>
        </div>
      </div>

      <div class="live-modal-actions">
        <button class="live-modal-cancel" @click="store.liveManagerOpen = false">取消</button>
        <button class="live-modal-primary" :disabled="busy || !selected.length" @click="doExport">
          {{ busy ? '处理中…' : `导出选中 ${selected.length} 个` }}
        </button>
      </div>
    </div>
  </div>
</template>
