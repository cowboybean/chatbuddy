<script setup>
import { onMounted } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'

/** V1.4 T1.46：发现 · 直播首页 —— 目前正在直播的伴侣直播间卡片列表。 */
const store = useAppStore()
onMounted(() => { if (!store.liveRooms.length) store.loadLiveRooms() })
</script>

<template>
  <div class="live-list-wrap">
    <div class="live-list-head">
      <div>
        <h2>正在直播</h2>
        <p>挑一个直播间进去坐坐，主播会和你聊天</p>
      </div>
      <button class="live-refresh" title="刷新" @click="store.loadLiveRooms()">
        <Icon name="refresh" :size="16" />
      </button>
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
  </div>
</template>
