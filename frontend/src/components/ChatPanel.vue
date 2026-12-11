<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'
import Avatar from './Avatar.vue'

/** 右侧内容区 · 微信 PC 风格聊天窗口（B 模块）。V1.2：顶栏移除「+」，用户气泡改用用户头像。 */
const store = useAppStore()
const draft = ref('')
const inputEl = ref(null)
const listEl = ref(null)
const showEmoji = ref(false)
const showMore = ref(false) // T1.39：顶栏「更多」下拉菜单
const EMOJIS = ['😊', '🥰', '😂', '🤔', '👍', '🌸', '🌙', '☕', '✨', '🐻', '💬', '❤️']

const statusText = computed(() => ({
  idle: '空闲', chat: '生成中', image: '生图中', tts: '语音中',
  offline: '离线', unknown: '连接中',
}[store.status] || store.status))
const ollamaText = computed(() => ({
  ready: '模型就绪', unreachable: 'Ollama 未启动', model_missing: '模型未拉取', unknown: '检测中',
}[store.ollama] || store.ollama))

const partnerName = computed(() =>
  store.currentProfile?.name || store.activeSession?.profile_name || '伴侣',
)
const partnerAvatar = computed(() =>
  store.currentProfile?.avatar || store.activeSession?.profile_avatar || '🙂',
)
const personalityName = computed(() =>
  store.presets.find((item) => item.id === store.personaId)?.name || '温和伴侣',
)
// V1.2：用户自己的头像（user_profile.avatar），与左上角一致
const userAvatar = computed(() => store.userProfile?.avatar || '🙂')
const userLabel = computed(() => store.userProfile?.nickname || store.userProfile?.name || '我')

const rendered = computed(() => {
  let last = 0
  return (store.messages || []).map((msg, index) => {
    const time = msg.createdAt ? new Date(msg.createdAt).getTime() : 0
    const showTime = index === 0 || (time && time - last > 5 * 60 * 1000)
    if (time) last = time
    return { ...msg, showTime, timeLabel: formatClock(msg.createdAt) }
  })
})

function formatClock(value) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const now = new Date()
  const hhmm = `${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`
  if (date.toDateString() === now.toDateString()) return hhmm
  return `${date.getMonth() + 1}/${date.getDate()} ${hhmm}`
}

function scrollToBottom() {
  nextTick(() => {
    if (listEl.value) listEl.value.scrollTop = listEl.value.scrollHeight
  })
}

function autoResize() {
  const el = inputEl.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 150)}px`
}

function onKeydown(event) {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault()
    submit()
  }
}

function submit() {
  const text = draft.value.trim()
  if (!text || store.busy) return
  draft.value = ''
  showEmoji.value = false
  autoResize()
  store.send(text)
}

function insertEmoji(emoji) {
  draft.value += emoji
  showEmoji.value = false
  nextTick(() => { inputEl.value?.focus(); autoResize() })
}

// T1.39：顶栏「更多」菜单
function openProfileFromMenu() {
  showMore.value = false
  if (store.currentProfile) store.openProfile(store.currentProfile.id)
}
function hideSessionFromMenu() {
  showMore.value = false
  store.hideCurrentSession()
}

// V1.2（D10）：顶栏「+」已移除，创建会话入口仅保留中间栏「+」（同伴侣只有一个会话）

watch(() => store.messages.length, scrollToBottom)
watch(() => store.messages[store.messages.length - 1]?.content, scrollToBottom)
watch(draft, autoResize)

// V1.2 补丁：伴侣回复完成后把焦点交还输入框（busy 由 true→false，输入框刚解除 disabled）。
// 覆盖流式完成、停止生成、非流式三种结束路径；仅在聊天面板可见时聚焦，
// 避免窄屏切到列表或切换到其它视图时抢焦点 / 唤起软键盘。
watch(
  () => store.busy,
  (isBusy, wasBusy) => {
    if (!wasBusy || isBusy) return
    nextTick(() => {
      const el = inputEl.value
      if (!el || el.disabled || el.offsetParent === null) return
      el.focus()
      autoResize()
    })
  },
)
</script>

<template>
  <div class="wx-chat-panel">
    <!-- 顶栏 -->
    <header class="wx-chat-head">
      <button class="wx-back" title="返回列表" @click="store.backToList()">
        <Icon name="back" :size="20" />
      </button>
      <div class="chat-head-main">
        <h2>{{ partnerName }}</h2>
        <p>
          {{ personalityName }}
          <span class="head-sep">·</span>
          <span :class="{ warn: store.ollama !== 'ready' }">{{ ollamaText }}</span>
          <span class="head-sep">·</span>
          {{ statusText }}
        </p>
      </div>
      <div class="chat-head-actions">
        <button title="查看伴侣档案" @click="openProfileFromMenu()">
          <Icon name="info" :size="19" />
        </button>
        <div class="chat-head-more">
          <button title="更多" @click.stop="showMore = !showMore"><Icon name="more" :size="19" /></button>
          <div v-if="showMore" class="chat-more-mask" @click="showMore = false"></div>
          <div v-if="showMore" class="chat-more-menu" @click.stop>
            <button @click="openProfileFromMenu()"><Icon name="info" :size="15" /> 查看伴侣档案</button>
            <button class="danger" @click="hideSessionFromMenu()"><Icon name="eye-off" :size="15" /> 隐藏该会话</button>
          </div>
        </div>
      </div>
    </header>

    <div v-if="store.error" class="wx-error-banner">
      <span>{{ store.error }}</span>
      <button @click="store.clearError()">关闭</button>
    </div>

    <!-- 消息流 -->
    <main ref="listEl" class="wx-message-list">
      <div v-if="!store.messages.length" class="wx-chat-empty">
        <p>还没有消息，和 {{ partnerName }} 打个招呼吧</p>
        <span>消息仅保存在本机 SQLite，不会上传云端</span>
      </div>

      <template v-for="msg in rendered" :key="msg.id">
        <div v-if="msg.showTime" class="wx-time-stamp">{{ msg.timeLabel }}</div>
        <div class="wx-msg-row" :class="msg.role">
          <Avatar
            :text="msg.role === 'assistant' ? partnerAvatar : userAvatar"
            :size="38"
          />
          <div class="wx-msg-body">
            <span class="wx-msg-name">{{ msg.role === 'assistant' ? partnerName : userLabel }}</span>
            <div class="wx-bubble">
              <template v-if="msg.content">{{ msg.content }}</template>
              <span v-else-if="msg.pending" class="thinking"><i></i><i></i><i></i> {{ store.querying ? '正在查询' : '正在输入' }}</span>
              <span v-else class="muted">（无内容）</span>
            </div>
          </div>
        </div>
      </template>
    </main>

    <!-- 输入区 -->
    <footer class="wx-composer">
      <div class="wx-toolbar">
        <div class="tool-wrap">
          <button title="表情" @click="showEmoji = !showEmoji"><Icon name="emoji" :size="19" /></button>
          <div v-if="showEmoji" class="emoji-panel">
            <button v-for="emoji in EMOJIS" :key="emoji" @click="insertEmoji(emoji)">{{ emoji }}</button>
          </div>
        </div>
        <button title="发送文件（只读占位）" @click="store.showNotice('文件能力暂不开放，仅作工具栏占位')">
          <Icon name="file" :size="19" />
        </button>
        <button title="截图（只读占位）" @click="store.showNotice('截图能力暂不开放，仅作工具栏占位')">
          <Icon name="scissors" :size="19" />
        </button>
        <button title="语音（V3.0 规划，暂不开放）" @click="store.showNotice('语音能力将在 V3.0 开放')">
          <Icon name="mic" :size="19" />
        </button>
      </div>

      <textarea
        ref="inputEl" v-model="draft" rows="1"
        :disabled="store.busy"
        :placeholder="store.querying ? '正在查询资料…' : (store.busy ? '正在生成回复…' : '输入消息，Enter 发送，Shift+Enter 换行')"
        spellcheck="false" @keydown="onKeydown"
      ></textarea>

      <div class="wx-composer-actions">
        <span class="composer-hint">本地推理 · 对话仅存本机</span>
        <button class="at-btn" title="提及（占位）" @click="draft += '@'">
          <Icon name="at" :size="17" />
        </button>
        <button v-if="store.streaming" class="wx-send stop" @click="store.stop()">停止</button>
        <button
          v-else class="wx-send"
          :disabled="!draft.trim() || store.busy || !store.canSend"
          @click="submit"
        >发送</button>
      </div>
    </footer>
  </div>
</template>
