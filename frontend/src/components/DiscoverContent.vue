<script setup>
import { computed } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'
import LiveRoomList from './LiveRoomList.vue'
import LiveRoomDetail from './LiveRoomDetail.vue'
import LiveRoomSettings from './LiveRoomSettings.vue'

/**
 * V1.4.1：发现页右分栏。
 * - 直播：liveView='list' 推荐 3 个直播间，'room' 直播间对话页，'settings' 独立设置页；
 *   首次进入无历史直接开场，有历史弹「开始新的直播 / 接上一次直播」；
 * - 朋友圈：仍为占位（本版不开发）。
 */
const store = useAppStore()
const tabs = {
  live: { title: '直播', icon: 'live', desc: '正在发生的 live 现场' },
  moments: { title: '朋友圈', icon: 'moments', desc: '彼此的近况与分享' },
}
const current = computed(() => tabs[store.discoverTab] || tabs.live)
const isLive = computed(() => store.discoverTab === 'live')
</script>

<template>
  <div class="wx-form-panel discover-content">
    <!-- 直播：列表 / 直播间 / 设置页三选一 -->
    <template v-if="isLive">
      <LiveRoomSettings v-if="store.liveView === 'settings'" />
      <LiveRoomDetail v-else-if="store.liveView === 'room'" />
      <template v-else>
        <div class="discover-head">
          <button class="wx-back" title="返回发现" @click="store.backToList()">
            <Icon name="back" :size="20" />
          </button>
          <h2>{{ current.title }}</h2>
        </div>
        <div class="discover-live-scroll"><LiveRoomList /></div>
      </template>
    </template>

    <!-- 朋友圈：占位 -->
    <template v-else>
      <div class="discover-head">
        <button class="wx-back" title="返回发现" @click="store.backToList()">
          <Icon name="back" :size="20" />
        </button>
        <h2>{{ current.title }}</h2>
      </div>
      <div class="discover-placeholder">
        <div class="discover-placeholder-icon">
          <Icon :name="current.icon" :size="46" />
        </div>
        <h3>{{ current.title }}</h3>
        <p>功能开发中，敬请期待</p>
        <span>{{ current.desc }} · 当前为占位页面</span>
      </div>
    </template>

    <!-- 退出重进：新开 / 续播 选择弹层 -->
    <div v-if="store.liveChoiceOpen" class="live-modal-mask" @click.self="store.liveChoiceOpen = false">
      <div class="live-modal">
        <h3>重新进入「{{ store.liveRoom?.name }}」</h3>
        <p>检测到上一次直播还有聊天内容，你想怎么继续？</p>
        <button class="live-modal-opt primary" @click="store.enterLiveRoom(store.liveRoom?.id, 'new')">
          <b>开始新的直播</b>
          <span>清除之前的聊天内容，重新开场</span>
        </button>
        <button class="live-modal-opt" @click="store.enterLiveRoom(store.liveRoom?.id, 'resume')">
          <b>接上一次直播</b>
          <span>保留聊天内容，接着和主播互动</span>
        </button>
        <button class="live-modal-cancel" @click="store.liveChoiceOpen = false">取消</button>
      </div>
    </div>
  </div>
</template>
