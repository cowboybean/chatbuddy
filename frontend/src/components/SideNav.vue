<script setup>
import { computed } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'
import Avatar from './Avatar.vue'

/** 左侧功能导航栏（约 60px）：用户头像 / 聊天 / 通讯录 / 只读占位 / 设置 / 更多。 */
const store = useAppStore()

const chatUnread = computed(() =>
  Object.values(store.unread || {}).reduce((sum, value) => sum + (Number(value) || 0), 0),
)
</script>

<template>
  <aside class="wx-rail">
    <div class="rail-top">
      <!-- V1.2：左上角为用户头像（user_profile.avatar），点击进入设置页编辑用户基本信息 -->
      <button
        class="rail-avatar" :class="{ active: store.activeNav === 'settings' }"
        :title="`${store.userProfile?.nickname || store.userProfile?.name || '我'} · 用户信息与设置`"
        @click="store.openSettings()"
      >
        <Avatar :text="store.userProfile?.avatar || '🙂'" :size="34" round />
      </button>
      <div class="rail-status" :class="store.status" :title="store.status"></div>
    </div>

    <nav class="rail-nav">
      <button
        class="rail-item" :class="{ active: store.activeNav === 'chat' }"
        title="聊天" @click="store.switchNav('chat')"
      >
        <Icon name="chat" :size="23" />
        <span v-if="chatUnread > 0" class="rail-badge">{{ chatUnread > 99 ? '99+' : chatUnread }}</span>
      </button>
      <button
        class="rail-item" :class="{ active: store.activeNav === 'contacts' }"
        title="通讯录" @click="store.switchNav('contacts')"
      >
        <Icon name="contacts" :size="23" />
      </button>
      <button
        class="rail-item" :class="{ active: store.activeNav === 'settings' }"
        title="设置与性格预设" @click="store.openSettings()"
      >
        <Icon name="settings" :size="22" />
      </button>
      <button class="rail-item muted" title="收藏（只读占位）" @click="store.showNotice('微信原生能力暂不开放，仅作占位')">
        <Icon name="star" :size="21" />
      </button>
      <button class="rail-item muted" title="相册（只读占位）" @click="store.showNotice('微信原生能力暂不开放，仅作占位')">
        <Icon name="folder" :size="21" />
      </button>
    </nav>

    <div class="rail-bottom">
      <button class="rail-item" title="更多" @click="store.showNotice('更多能力将在后续版本开放')">
        <Icon name="more" :size="22" />
      </button>
    </div>
  </aside>
</template>
