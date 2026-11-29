<script setup>
import { computed, onMounted, onUnmounted } from 'vue'
import { useAppStore } from '../stores'
import SideNav from '../components/SideNav.vue'
import ConversationList from '../components/ConversationList.vue'
import ContactsPanel from '../components/ContactsPanel.vue'
import ChatPanel from '../components/ChatPanel.vue'
import ProfileDetail from '../components/ProfileDetail.vue'
import AddCompanion from '../components/AddCompanion.vue'
import NearbyPanel from '../components/NearbyPanel.vue'
import SettingsPanel from '../components/SettingsPanel.vue'
import DiscoverList from '../components/DiscoverList.vue'
import DiscoverContent from '../components/DiscoverContent.vue'
import EmptyState from '../components/EmptyState.vue'

/**
 * V1.1 微信 PC 三栏主框架（A 模块 / D1）：
 * 左功能栏 60px / 中间栏 240px（会话列表 ↔ 通讯录）/ 右侧内容区路由。
 * 窄屏折叠为单栏逐级切换，保留响应式。
 */
const store = useAppStore()
let statusTimer = null

const listComponent = computed(() => {
  if (store.activeNav === 'discover') return DiscoverList // T1.40：发现页左分栏
  return store.activeNav === 'contacts' ? ContactsPanel : ConversationList
})
const contentComponent = computed(() => ({
  chat: ChatPanel,
  profile: ProfileDetail,
  add: AddCompanion,
  nearby: NearbyPanel,
  settings: SettingsPanel,
  discover: DiscoverContent, // T1.40：发现页右分栏占位
  empty: null,
}[store.contentRoute] || null))
const emptyTitle = computed(() =>
  store.activeNav === 'contacts' ? '选择一位伴侣查看档案' : '选择一个会话开始聊天',
)
const contentKey = computed(() => {
  if (store.contentRoute === 'discover') return `discover:${store.discoverTab}`
  return `${store.contentRoute}:${store.contentRoute === 'profile' ? store.selectedProfileId : store.sessionId}`
})

onMounted(async () => {
  await store.init()
  // 可选视图直达参数（便于验收 / 截图，不影响默认行为）：
  // ?v=contacts | nearby | add | settings | discover | profile:<id>
  const params = new URLSearchParams(window.location.search)
  const session = params.get('s')
  if (session) await store.selectSession(session)
  const view = params.get('v')
  if (view === 'contacts') await store.switchNav('contacts')
  else if (view === 'nearby') await store.openNearby()
  else if (view === 'add') await store.openAdd()
  else if (view === 'settings') await store.openSettings()
  else if (view === 'discover') await store.openDiscover()
  else if (view && view.startsWith('profile:')) await store.openProfile(view.slice(8))
  statusTimer = setInterval(() => store.refreshStatus(), 15000)
})
onUnmounted(() => { if (statusTimer) clearInterval(statusTimer) })
</script>

<template>
  <div
    class="wx-app"
    :class="{
      'mobile-content': store.mobileView === 'content',
      'no-list': store.activeNav === 'settings',
      'discover': store.activeNav === 'discover',
    }"
  >
    <SideNav />

    <section class="wx-list" :class="{ 'hide-mobile': store.mobileView === 'content' }">
      <component :is="listComponent" />
    </section>

    <section class="wx-content" :class="{ 'hide-mobile': store.mobileView === 'list' }">
      <component v-if="contentComponent" :is="contentComponent" :key="contentKey" />
      <EmptyState v-else :title="emptyTitle" />
    </section>

    <transition name="fade">
      <div v-if="store.notice" class="wx-toast">{{ store.notice }}</div>
    </transition>
  </div>
</template>
