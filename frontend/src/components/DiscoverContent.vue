<script setup>
import { computed, ref, watch } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'
import LiveRoomList from './LiveRoomList.vue'
import LiveRoomDetail from './LiveRoomDetail.vue'

/**
 * V1.4 T1.46：发现页右分栏。
 * - 直播：liveView='list' 显示直播间卡片列表，'room' 显示直播间对话页；
 *   首次进入无历史直接开场，有历史弹「开始新的直播 / 接上一次直播」；
 *   「直播间设置」弹层配置保留字段（D21）。
 * - 朋友圈：仍为占位（本版不开发）。
 */
const store = useAppStore()
const tabs = {
  live: { title: '直播', icon: 'live', desc: '正在发生的 live 现场' },
  moments: { title: '朋友圈', icon: 'moments', desc: '彼此的近况与分享' },
}
const current = computed(() => tabs[store.discoverTab] || tabs.live)
const isLive = computed(() => store.discoverTab === 'live')

// 直播间设置草稿
const reservedDraft = ref([])
watch(() => store.liveSettingsOpen, (open) => {
  if (open) {
    reservedDraft.value = (store.liveRoom?.reserved_fields || []).map((f) => ({
      key: f.key || '', label: f.label || '', value: f.value || '',
    }))
  }
})
function addReserved() { reservedDraft.value.push({ key: '', label: '', value: '' }) }
function removeReserved(index) { reservedDraft.value.splice(index, 1) }
async function saveReserved() {
  await store.saveLiveRoomSettings(
    reservedDraft.value.filter((f) => (f.label || '').trim() || (f.value || '').trim()),
  )
}
</script>

<template>
  <div class="wx-form-panel discover-content">
    <!-- 直播：列表 / 直播间二选一 -->
    <template v-if="isLive">
      <LiveRoomDetail v-if="store.liveView === 'room'" />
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

    <!-- 直播间设置：保留字段配置 -->
    <div v-if="store.liveSettingsOpen" class="live-modal-mask" @click.self="store.liveSettingsOpen = false">
      <div class="live-modal live-modal-settings">
        <h3>直播间设置</h3>
        <p>配置本直播间的保留字段，会作为每轮回复的第 5 项一起展示。</p>
        <div class="live-reserved-editor">
          <div v-for="(f, i) in reservedDraft" :key="i" class="live-reserved-row">
            <input v-model="f.label" class="live-field-label" placeholder="字段名" maxlength="30" />
            <input v-model="f.value" class="live-field-value" placeholder="字段值" maxlength="120" />
            <button title="删除" @click="removeReserved(i)"><Icon name="close" :size="14" /></button>
          </div>
          <button class="live-add-field" @click="addReserved">
            <Icon name="plus" :size="14" /> 添加字段
          </button>
        </div>
        <div class="live-modal-actions">
          <button class="live-modal-cancel" @click="store.liveSettingsOpen = false">取消</button>
          <button class="live-modal-primary" @click="saveReserved">保存</button>
        </div>
      </div>
    </div>
  </div>
</template>
