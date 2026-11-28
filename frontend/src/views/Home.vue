<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useAppStore } from '../stores'

const store = useAppStore()
const draft = ref('')
const draftPersona = ref('default')
const draftPrompt = ref('')
const inputEl = ref(null)
const listEl = ref(null)
let statusTimer = null

const statusText = computed(() => ({
  idle: '空闲',
  chat: '生成中',
  image: '生图中',
  tts: '语音中',
  offline: '离线',
  unknown: '连接中',
}[store.status] || store.status))

const ollamaText = computed(() => ({
  ready: '模型就绪',
  unreachable: 'Ollama 未启动',
  model_missing: '模型未拉取',
  unknown: '检测中',
}[store.ollama] || store.ollama))

function scrollToBottom() {
  nextTick(() => {
    if (listEl.value) listEl.value.scrollTop = listEl.value.scrollHeight
  })
}

function autoResize() {
  const el = inputEl.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 160)}px`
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
  autoResize()
  store.send(text)
}

async function createNew() {
  if (store.busy) {
    store.showNotice('请等待当前回复完成')
    return
  }
  try {
    await store.newSession()
    draft.value = ''
    store.showNotice('已新建会话')
    scrollToBottom()
  } catch (err) {
    store.showNotice(err.message || '新建会话失败')
  }
}

function openSettings() {
  draftPersona.value = store.personaId
  draftPrompt.value = store.systemPrompt
  store.settingsOpen = true
}

function choosePreset(pid) {
  draftPersona.value = pid
  const found = store.personas.find((item) => item.id === pid)
  if (found) draftPrompt.value = found.system_prompt
}

async function saveSettings() {
  const prompt = draftPrompt.value.trim()
  if (!prompt) {
    store.showNotice('人设内容不能为空')
    return
  }
  try {
    await store.savePersona(draftPersona.value, prompt)
    store.settingsOpen = false
  } catch (err) {
    store.showNotice(err.message || '保存失败')
  }
}

watch(() => store.messages.length, scrollToBottom)
watch(() => store.messages[store.messages.length - 1]?.content, scrollToBottom)
watch(draft, autoResize)

onMounted(async () => {
  await store.init()
  statusTimer = setInterval(() => store.refreshStatus(), 15000)
  autoResize()
  scrollToBottom()
})
onUnmounted(() => {
  if (statusTimer) clearInterval(statusTimer)
})
</script>

<template>
  <div class="chat-page">
    <header class="topbar">
      <div class="brand">
        <span class="logo-dot"></span>
        <h1>chatbuddy</h1>
        <span class="version">v{{ store.version || '1.0.0' }}</span>
      </div>
      <div class="topbar-right">
        <span class="status-chip" :class="store.status">
          <i class="dot"></i>{{ statusText }}
        </span>
        <button class="text-btn" @click="createNew">新会话</button>
        <button class="text-btn" @click="openSettings">设置</button>
      </div>
    </header>

    <div class="subbar">
      <span class="subitem">模型 <b>{{ store.model || '—' }}</b></span>
      <span class="subitem" :class="{ warn: store.ollama !== 'ready' }">{{ ollamaText }}</span>
      <span class="subitem">轮次 {{ store.turnCount }}</span>
    </div>

    <div v-if="store.error" class="error-banner">
      <span>{{ store.error }}</span>
      <button @click="store.clearError()">关闭</button>
    </div>

    <main ref="listEl" class="message-list">
      <div v-if="!store.messages.length" class="empty-state">
        <h2>开始一段对话</h2>
        <p>本地运行 · 人设可在「设置」中调整 · 消息仅保存在本机</p>
      </div>

      <div
        v-for="msg in store.messages"
        :key="msg.id"
        class="message-row"
        :class="msg.role"
      >
        <div class="bubble">
          <template v-if="msg.content">{{ msg.content }}</template>
          <span v-else-if="msg.pending" class="thinking">
            <i></i><i></i><i></i> 思考中
          </span>
          <span v-else class="muted">（无内容）</span>
        </div>
      </div>
    </main>

    <footer class="composer">
      <div class="composer-inner">
        <textarea
          ref="inputEl"
          v-model="draft"
          rows="1"
          :disabled="store.busy"
          :placeholder="store.busy ? '正在生成回复…' : '输入消息，Enter 发送，Shift+Enter 换行'"
          @keydown="onKeydown"
        ></textarea>
        <button v-if="store.streaming" class="send-btn stop" @click="store.stop()">停止</button>
        <button
          v-else
          class="send-btn"
          :disabled="!draft.trim() || store.busy || !store.canSend"
          @click="submit"
        >发送</button>
      </div>
      <p class="composer-hint">本地推理 · 对话保存在本机 SQLite · 内容不会上传到云端</p>
    </footer>

    <transition name="fade">
      <div v-if="store.settingsOpen" class="drawer-mask" @click.self="store.settingsOpen = false">
        <aside class="drawer">
          <div class="drawer-head">
            <h2>人设设置</h2>
            <button class="text-btn" @click="store.settingsOpen = false">关闭</button>
          </div>
          <p class="drawer-tip">设置绑定到当前会话；切换后多轮对话仍保持人设一致。</p>

          <h3>预设人设</h3>
          <div class="preset-list">
            <button
              v-for="persona in store.personas"
              :key="persona.id"
              class="preset"
              :class="{ active: draftPersona === persona.id }"
              @click="choosePreset(persona.id)"
            >
              <strong>{{ persona.name }}</strong>
              <small>{{ persona.description }}</small>
            </button>
          </div>

          <h3>系统提示词</h3>
          <textarea v-model="draftPrompt" class="prompt-input" rows="7" maxlength="2000"></textarea>

          <div class="drawer-actions">
            <button class="ghost" @click="store.settingsOpen = false">取消</button>
            <button class="primary" @click="saveSettings">保存到当前会话</button>
          </div>
        </aside>
      </div>
    </transition>

    <transition name="fade">
      <div v-if="store.notice" class="toast">{{ store.notice }}</div>
    </transition>
  </div>
</template>
