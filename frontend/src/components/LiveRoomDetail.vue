<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'

/**
 * V1.4 T1.46：直播间对话页。
 * 每轮主播消息按 D18 的 5 项结构化渲染：
 * ① 直播间基础信息 ② 画面描述 ③ 主播本轮要说的话 ④ 热心观众弹幕 ⑤ 可选保留字段。
 * 底部发言框在 3 分钟窗口内可用；倒计时归零由 store 自动触发超时轮。
 */
const store = useAppStore()
const draft = ref('')
const feedEl = ref(null)
const inputEl = ref(null)

const room = computed(() => store.liveRoom || {})
const countdownText = computed(() => {
  const n = Math.max(0, store.liveCountdown || 0)
  return `${String(Math.floor(n / 60)).padStart(2, '0')}:${String(n % 60).padStart(2, '0')}`
})
const lastRoomInfo = computed(() => {
  for (let i = store.liveMessages.length - 1; i >= 0; i -= 1) {
    const m = store.liveMessages[i]
    if (m.role === 'host' && m.payload?.room_info) return m.payload.room_info
  }
  return { viewers: room.value.viewers || 0, likes: room.value.likes || 0 }
})
const canSend = computed(() => !store.liveBusy && !!store.liveSessionId && !!draft.value.trim())
const showDanmaku = computed(() => room.value.show_danmaku !== false && room.value.show_danmaku !== 0)

watch(() => store.liveMessages.length, async () => {
  await nextTick()
  if (feedEl.value) feedEl.value.scrollTop = feedEl.value.scrollHeight
})

// 主播这一轮回复结束后（liveBusy 由 true 回到 false，含开场轮与发言轮）
// 把光标交还给输入框，用户可以直接接着聊，不必再点一次。
// 页面在后台时不抢焦点，避免影响其它标签页的输入。
watch(() => store.liveBusy, async (busy, wasBusy) => {
  if (busy || !wasBusy) return
  await nextTick()
  focusInput()
})

function focusInput() {
  const el = inputEl.value
  if (!el || el.disabled) return
  if (typeof document !== 'undefined' && document.hidden) return
  el.focus({ preventScroll: true })
}

async function send() {
  const text = draft.value.trim()
  if (!text || !canSend.value) return
  draft.value = ''
  await store.sendLiveRound(text)
  // 兜底：某些路径（如跳过轮/失败）里 liveBusy 未必发生翻转，这里再交还一次焦点。
  await nextTick()
  focusInput()
}
function onKeydown(e) {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() }
}
function payloadOf(m) {
  return m.payload && typeof m.payload === 'object' ? m.payload : {}
}
</script>

<template>
  <div class="live-room">
    <div class="live-room-head">
      <button class="live-back" title="退出直播间" @click="store.leaveLiveRoom()">
        <Icon name="back" :size="20" />
      </button>
      <span class="live-room-avatar">{{ room.avatar || '🎙️' }}</span>
      <div class="live-room-title">
        <h2>{{ room.name }}</h2>
        <p>{{ room.host_name }} · {{ room.topic }}</p>
      </div>
      <div class="live-room-stats">
        <span title="观众人数"><Icon name="users" :size="14" /> {{ lastRoomInfo.viewers }}</span>
        <span title="点赞数"><Icon name="heart" :size="14" /> {{ lastRoomInfo.likes }}</span>
        <span class="live-friend-chip" :class="{ 'is-friend': room.friend?.is_friend }">
          {{ room.friend?.is_friend ? '已加好友' : '未加好友' }}
        </span>
      </div>
      <button class="live-settings-btn" title="直播间设置" @click="store.openLiveRoomSettings()">
        <Icon name="settings" :size="18" />
      </button>
    </div>

    <div class="live-timer-bar">
      <span class="live-timer-dot"></span>
      <span v-if="store.liveBusy">主播正在组织语言…</span>
      <span v-else>发言窗口剩余 <b>{{ countdownText }}</b>，超时后主播会接着弹幕继续播</span>
      <div class="live-timer-track">
        <div
          class="live-timer-fill"
          :style="{ width: `${Math.round((store.liveCountdown / Math.max(1, store.liveWindowSeconds)) * 100)}%` }"
        ></div>
      </div>
    </div>

    <div ref="feedEl" class="live-feed">
      <div v-if="!store.liveMessages.length" class="live-feed-empty">
        正在准备直播…
      </div>
      <template v-for="(m, index) in store.liveMessages" :key="`${index}-${m.round_no}-${m.role}`">
        <!-- 用户发言（发出即上屏，主播这一轮生成完再用真实记录覆盖） -->
        <div v-if="m.role === 'user'" class="live-user-row" :class="{ 'is-pending': m.pending, 'is-failed': m.failed }">
          <div class="live-user-main">
            <div class="live-user-bubble">{{ m.content }}</div>
            <span v-if="m.pending" class="live-user-state">已发送 · 主播正在回应</span>
            <span v-else-if="m.failed" class="live-user-state">未送达，可再说一次</span>
          </div>
          <span class="live-user-avatar">🙂</span>
        </div>

        <!-- 主播每轮 5 项结构化消息 -->
        <div v-else class="live-host-card">
          <div class="live-host-card-top">
            <span class="live-host-avatar">{{ room.avatar || '🎙️' }}</span>
            <b>{{ room.host_name }}</b>
            <span class="live-round-no">第 {{ m.round_no }} 轮</span>
            <span v-if="m.trigger === 'timeout'" class="live-round-auto">自动续播</span>
            <span v-else-if="m.trigger === 'enter'" class="live-round-auto">开场</span>
            <span class="live-host-time">{{ (m.created_at || '').slice(11, 19) }}</span>
          </div>

          <!-- ① 直播间基础信息 -->
          <div class="live-block live-block-info">
            <span class="live-block-label">直播间信息</span>
            <span><Icon name="users" :size="13" /> {{ payloadOf(m).room_info?.viewers ?? lastRoomInfo.viewers }} 人在看</span>
            <span><Icon name="heart" :size="13" /> {{ payloadOf(m).room_info?.likes ?? lastRoomInfo.likes }} 赞</span>
            <span class="live-info-topic">{{ payloadOf(m).room_info?.topic || room.topic }}</span>
          </div>

          <!-- ② 当前画面描述 -->
          <div class="live-block live-block-scene">
            <span class="live-block-label">当前画面</span>
            <p>{{ payloadOf(m).scene || m.content }}</p>
          </div>

          <!-- ③ 主播本轮要说的话 -->
          <div class="live-speech">
            <span class="live-speech-quote">“</span>
            <p>{{ payloadOf(m).speech || m.content }}</p>
          </div>

          <!-- ④ 热心观众弹幕（可在直播间设置里关闭展示） -->
          <div v-if="showDanmaku && (payloadOf(m).danmaku || []).length" class="live-block live-block-danmaku">
            <span class="live-block-label">热心观众弹幕</span>
            <div class="live-danmaku-list">
              <span v-for="(d, i) in (payloadOf(m).danmaku || [])" :key="i" class="live-danmaku">
                {{ d }}
              </span>
            </div>
          </div>

          <!-- ⑤ 可选保留字段（直播间设置里配置） -->
          <div v-if="(payloadOf(m).reserved || []).length" class="live-block live-block-reserved">
            <span class="live-block-label">直播间保留字段</span>
            <div class="live-reserved-list">
              <span v-for="(f, i) in payloadOf(m).reserved" :key="i" class="live-reserved">
                <b>{{ f.label }}</b>{{ f.value ? `：${f.value}` : '' }}
              </span>
            </div>
          </div>
        </div>
      </template>
    </div>

    <div class="live-composer">
      <textarea
        ref="inputEl"
        v-model="draft"
        class="live-input"
        rows="2"
        :placeholder="store.liveBusy ? '主播正在回应你，说完这轮就能接着聊…' : '在直播间说点什么（Enter 发送，Shift+Enter 换行）'"
        :disabled="store.liveBusy"
        @keydown="onKeydown"
      ></textarea>
      <button class="live-send" :disabled="!canSend" @click="send">
        <Icon name="send" :size="16" /> 发送
      </button>
    </div>
  </div>
</template>
