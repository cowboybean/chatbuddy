<script setup>
import { computed, ref } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'
import Avatar from './Avatar.vue'

/** 中间栏 · 微信式会话列表（B 模块）：头像 / 名称 / 时间 / 预览 / 未读红点 / 选中高亮。 */
const store = useAppStore()
const showCreateMenu = ref(false)

// T1.39：隐藏的会话仍保留在 store.sessions 中（聊天记录不动），仅从列表移除
const visible = computed(() => (store.sessions || []).filter((item) => !store.isHidden(item.id)))
const hasSessions = computed(() => (store.sessions || []).length > 0)

const filtered = computed(() => {
  const keyword = (store.searchQuery || '').trim().toLowerCase()
  const list = visible.value
  if (!keyword) return list
  return list.filter((item) =>
    [item.profile_name, item.title, item.last_message].some((value) =>
      (value || '').toLowerCase().includes(keyword),
    ),
  )
})

function formatTime(value) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const now = new Date()
  const sameDay = date.toDateString() === now.toDateString()
  const time = `${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`
  if (sameDay) return time
  const yesterday = new Date(now.getTime() - 86400000)
  if (date.toDateString() === yesterday.toDateString()) return '昨天'
  return `${date.getMonth() + 1}/${date.getDate()}`
}

function displayName(item) {
  return item.profile_name || item.title || '新会话'
}

async function createWith(profileId) {
  showCreateMenu.value = false
  try {
    const result = await store.newSession(profileId)
    if (!result) return
    store.showNotice(result.reused ? '已打开 TA 的现有会话' : '已新建会话')
  } catch (err) {
    store.showNotice(err.message || '新建会话失败')
  }
}
</script>

<template>
  <div class="wx-list-panel">
    <div class="wx-list-head">
      <div class="wx-search">
        <Icon name="search" :size="15" />
        <input v-model="store.searchQuery" type="text" placeholder="搜索" spellcheck="false" />
        <button v-if="store.searchQuery" class="search-clear" title="清除" @click="store.searchQuery = ''">
          <Icon name="close" :size="13" />
        </button>
      </div>
      <div class="create-wrap">
        <button class="wx-plus" title="发起会话（选择伴侣）" @click="showCreateMenu = !showCreateMenu">
          <Icon name="plus" :size="17" />
        </button>
        <div v-if="showCreateMenu" class="create-menu">
          <p class="create-menu-title">选择伴侣打开会话 <small>每位伴侣只有一个会话</small></p>
          <button
            v-for="profile in store.profiles" :key="profile.id"
            class="create-menu-item" @click="createWith(profile.id)"
          >
            <Avatar :text="profile.avatar" :size="24" />
            <span>{{ profile.alias || profile.name }}</span>
            <span v-if="profile.is_default" class="tag-default">默认</span>
          </button>
          <p v-if="!store.profiles.length" class="create-menu-empty">暂无伴侣，请先到通讯录添加</p>
        </div>
      </div>
    </div>

    <div class="wx-list-scroll">
      <button
        v-for="item in filtered" :key="item.id"
        class="wx-conv-item"
        :class="{ active: item.id === store.sessionId }"
        @click="store.selectSession(item.id)"
      >
        <Avatar :text="item.profile_avatar || '🙂'" :size="42" />
        <div class="conv-main">
          <div class="conv-line">
            <span class="conv-name">{{ displayName(item) }}</span>
            <span class="conv-time">{{ formatTime(item.updated_at) }}</span>
          </div>
          <div class="conv-line">
            <span class="conv-preview">{{ item.last_message || '暂无消息' }}</span>
            <span v-if="store.unread[item.id]" class="conv-unread">{{ store.unread[item.id] }}</span>
            <Icon v-else name="more" :size="14" class="conv-mute" />
          </div>
        </div>
      </button>

      <div v-if="!filtered.length" class="wx-list-empty">
        <p>{{ store.searchQuery ? '没有匹配的会话' : hasSessions ? '暂无显示的会话' : '还没有会话' }}</p>
        <span v-if="!store.searchQuery">点击右上角 + 或在通讯录选择伴侣，重新打开会话</span>
      </div>
    </div>

    <div class="wx-list-foot">
      <span class="dot" :class="store.ollama"></span>
      {{ store.ollama === 'ready' ? '模型就绪' : store.ollama === 'offline' ? '服务离线' : '检测中' }}
      <span class="foot-sep">·</span> v{{ store.version || '1.1.0' }}
    </div>
  </div>
</template>
