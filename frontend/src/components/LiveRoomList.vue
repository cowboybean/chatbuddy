<script setup>
import { onMounted, ref } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'
import LiveRoomImport from './LiveRoomImport.vue'
import LiveRoomManager from './LiveRoomManager.vue'

/**
 * V1.4.1：发现 · 直播首页 —— 每次推荐 9 个直播间，点「换一批」重新随机抽一批。
 * V1.4.2：新增工具栏（新建 / 导入 / 导出），导入走「选文件 → 预览确认 → 逐条处理同名」。
 */
const store = useAppStore()
const fileInput = ref(null)

onMounted(() => {
  if (!store.liveRooms.length) store.loadLiveRooms()
  store.loadAllLiveRooms()
})

function refresh() { store.refreshLiveRooms() }

function pickFile() {
  fileInput.value?.click()
}

/** 兼容三种写法：导出文件整体 { rooms: [...] }、纯数组、单个直播间对象。 */
function normalizeFile(parsed) {
  if (Array.isArray(parsed)) return parsed
  if (parsed && Array.isArray(parsed.rooms)) return parsed.rooms
  if (parsed && typeof parsed === 'object') return [parsed]
  return []
}

function cleanRoom(raw) {
  const src = raw && typeof raw === 'object' ? raw : {}
  return {
    name: String(src.name || '').trim().slice(0, 40),
    title: String(src.title || '').trim().slice(0, 120),
    avatar: String(src.avatar || '🎙️').trim().slice(0, 8) || '🎙️',
    host_name: String(src.host_name || '').trim().slice(0, 40),
    topic: String(src.topic || '').trim().slice(0, 100),
    synopsis: String(src.synopsis || '').trim().slice(0, 600),
    viewers_base: Math.max(0, Number(src.viewers_base) || 0),
    likes_base: Math.max(0, Number(src.likes_base) || 0),
    show_danmaku: src.show_danmaku !== false && src.show_danmaku !== 0,
    reserved_fields: Array.isArray(src.reserved_fields)
      ? src.reserved_fields.slice(0, 12).map((f) => ({
        key: String(f?.key || f?.label || '').slice(0, 30),
        label: String(f?.label || f?.key || '').slice(0, 30),
        value: String(f?.value || '').slice(0, 120),
      }))
      : [],
  }
}

async function onFileChange(event) {
  const file = event.target.files?.[0]
  event.target.value = '' // 允许重复选同一个文件
  if (!file) return
  let parsed = null
  try {
    parsed = JSON.parse(await file.text())
  } catch {
    store.showNotice('这个文件不是有效的 JSON，导入失败')
    return
  }
  const rooms = normalizeFile(parsed).map(cleanRoom).filter((room) => room.name)
  if (!rooms.length) {
    store.showNotice('文件里没有可导入的直播间')
    return
  }
  const local = await store.loadAllLiveRooms()
  const byName = new Map((local || []).map((room) => [room.name, room]))
  store.liveImportItems = rooms.map((data, index) => {
    const same = byName.get(data.name)
    return {
      key: `${index}-${data.name}`,
      data,
      conflictId: same?.id || '',
      conflictName: same?.name || '',
      mode: 'rename', // 默认重命名新建，绝不悄悄覆盖本地配置
      selected: true,
    }
  })
  store.liveImportFileName = file.name
  store.liveImportOpen = true
}
</script>

<template>
  <div class="live-list-wrap">
    <div class="live-list-head">
      <div>
        <h2>正在直播 · 为你推荐 9 个</h2>
        <p>每次为你挑 9 个直播间，点「换一批」重新随机一遍</p>
      </div>
      <button class="live-refresh" title="换一批" @click="refresh">
        <Icon name="refresh" :size="15" />
        <span>换一批</span>
      </button>
    </div>

    <!-- V1.4.2：直播间管理工具栏 -->
    <div class="live-toolbar">
      <button class="live-tool-btn is-primary" @click="store.startCreateLiveRoom()">
        <Icon name="plus" :size="14" /><span>新建直播间</span>
      </button>
      <button class="live-tool-btn" @click="pickFile">
        <Icon name="upload" :size="14" /><span>导入</span>
      </button>
      <button class="live-tool-btn" @click="store.liveManagerOpen = true">
        <Icon name="download" :size="14" /><span>导出</span>
      </button>
      <input
        ref="fileInput"
        class="live-file-input"
        type="file"
        accept="application/json,.json"
        @change="onFileChange"
      />
    </div>

    <div v-if="!store.liveRooms.length" class="live-list-empty">
      <Icon name="live" :size="40" />
      <p>暂时没有正在直播的节目</p>
    </div>

    <div v-else class="live-card-grid">
      <button
        v-for="room in store.liveRooms"
        :key="room.id"
        class="live-card"
        @click="store.openLiveRoom(room.id)"
      >
        <div class="live-card-cover">
          <span class="live-card-avatar">{{ room.avatar }}</span>
          <span class="live-badge"><i></i> 直播中</span>
          <span class="live-card-viewers">
            <Icon name="users" :size="13" /> {{ room.viewers }}
          </span>
        </div>
        <div class="live-card-body">
          <h3>{{ room.name }}</h3>
          <p class="live-card-title">{{ room.title || room.topic }}</p>
          <p v-if="room.synopsis" class="live-card-synopsis">{{ room.synopsis }}</p>
          <div class="live-card-meta">
            <span class="live-host"><b>{{ room.host_name }}</b> · 主播</span>
            <span
              class="live-friend-tag"
              :class="{ 'is-friend': room.friend?.is_friend }"
            >
              <Icon :name="room.friend?.is_friend ? 'check' : 'users'" :size="12" />
              {{ room.friend?.is_friend ? '已加好友' : '未加好友' }}
            </span>
          </div>
          <p class="live-card-hint">
            {{ room.friend?.is_friend
              ? '进入后会带上你们的聊天回忆'
              : '进入后不加载聊天记录' }}
          </p>
        </div>
        <span class="live-card-enter">进入直播间 <Icon name="back" :size="13" /></span>
      </button>
    </div>

    <LiveRoomImport />
    <LiveRoomManager />
  </div>
</template>
