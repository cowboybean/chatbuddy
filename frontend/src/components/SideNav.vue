<script setup>
import { computed, ref } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'
import Avatar from './Avatar.vue'

/**
 * 左侧功能导航栏（约 60px）：用户头像 / 聊天 / 通讯录 / 发现 / 更多。
 * V1.2 补丁 T1.40：独立「设置」按钮迁入「更多」弹出菜单；「收藏」占位改为「发现」。
 */
const store = useAppStore()
const showMore = ref(false)

const chatUnread = computed(() =>
  Object.values(store.unread || {}).reduce((sum, value) => sum + (Number(value) || 0), 0),
)

function openSettingsFromMenu() {
  showMore.value = false
  store.openSettings()
}
function openPlaceholder(label) {
  showMore.value = false
  store.showNotice(`${label}为微信原生能力，暂不开放，仅作占位`)
}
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
      <!-- T1.40：原「收藏」占位改为「发现」，点击打开左右分栏的发现页 -->
      <button
        class="rail-item" :class="{ active: store.activeNav === 'discover' }"
        title="发现" @click="store.openDiscover()"
      >
        <Icon name="discover" :size="22" />
      </button>
    </nav>

    <div class="rail-bottom">
      <!-- T1.40：「更多」弹出菜单，设置入口迁入此处（窄屏同样可见） -->
      <div class="rail-more-wrap">
        <button
          class="rail-item" :class="{ active: showMore || store.activeNav === 'settings' }"
          title="更多" @click.stop="showMore = !showMore"
        >
          <Icon name="more" :size="22" />
        </button>
        <div v-if="showMore" class="rail-more-mask" @click="showMore = false"></div>
        <div v-if="showMore" class="rail-more-menu" @click.stop>
          <div class="rail-more-title">更多</div>
          <button @click="openSettingsFromMenu()"><Icon name="settings" :size="16" /> 设置</button>
          <button @click="openPlaceholder('相册')"><Icon name="folder" :size="16" /> 相册</button>
          <p class="rail-more-note">微信原生能力暂不开放，仅作占位</p>
        </div>
      </div>
    </div>
  </aside>
</template>
