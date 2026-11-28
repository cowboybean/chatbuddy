import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import * as api from '../api'

const SESSION_KEY = 'chatbuddy.session_id'

/** 全局应用状态：会话、消息、busy、人设、服务状态、语音开关（M3 预留）。 */
export const useAppStore = defineStore('app', () => {
  const sessionId = ref(localStorage.getItem(SESSION_KEY) || '')
  const messages = ref([])
  const busy = ref(false)
  const streaming = ref(false)
  const status = ref('unknown')
  const version = ref('')
  const model = ref('')
  const ollama = ref('unknown')
  const turnCount = ref(0)
  const personas = ref([])
  const personaId = ref('default')
  const systemPrompt = ref('')
  const error = ref('')
  const notice = ref('')
  const voiceEnabled = ref(false) // M3 语音开关预留
  const settingsOpen = ref(false)

  let controller = null
  let noticeTimer = null

  const canSend = computed(() => !busy.value && !!sessionId.value && status.value !== 'offline')

  function showNotice(text) {
    notice.value = text
    if (noticeTimer) clearTimeout(noticeTimer)
    noticeTimer = setTimeout(() => { notice.value = '' }, 3200)
  }

  function setSession(id) {
    sessionId.value = id
    localStorage.setItem(SESSION_KEY, id)
  }

  function clearError() { error.value = '' }

  async function refreshStatus() {
    try {
      const res = await api.fetchStatus()
      const data = res.data || {}
      status.value = data.status || 'unknown'
      version.value = data.version || ''
      model.value = data.model || ''
      ollama.value = data.ollama || 'unknown'
      turnCount.value = data.context?.turns ?? turnCount.value
    } catch {
      status.value = 'offline'
    }
  }

  async function loadPersonas() {
    try {
      const res = await api.listPersonas()
      personas.value = res.data?.personas || []
    } catch {
      personas.value = []
    }
  }

  async function loadHistory() {
    const res = await api.fetchHistory(sessionId.value)
    const data = res.data || {}
    messages.value = (data.messages || []).map((item) => ({
      id: item.id,
      role: item.role,
      content: item.content,
      createdAt: item.created_at,
      pending: false,
    }))
    personaId.value = data.persona_id || 'default'
    systemPrompt.value = data.system_prompt || ''
  }

  async function newSession() {
    const res = await api.createSession({
      persona_id: personaId.value === 'custom' ? undefined : personaId.value,
      system_prompt: personaId.value === 'custom' ? systemPrompt.value : undefined,
    })
    setSession(res.data.session_id)
    messages.value = []
    personaId.value = res.data.persona_id || 'default'
    systemPrompt.value = res.data.system_prompt || ''
    error.value = ''
  }

  async function init() {
    await Promise.all([refreshStatus(), loadPersonas()])
    if (sessionId.value) {
      try {
        await loadHistory()
      } catch {
        // 会话已失效（如清库）：静默新建，保证刷新后永远可用
        await newSession()
      }
    } else {
      await newSession()
    }
  }

  async function savePersona(pid, prompt) {
    if (!sessionId.value) return
    await api.updatePersona(sessionId.value, {
      persona_id: pid,
      system_prompt: prompt,
    })
    personaId.value = 'custom'
    systemPrompt.value = prompt
    showNotice('人设已保存到当前会话')
  }

  async function selectPreset(pid) {
    if (!sessionId.value) return
    const res = await api.updatePersona(sessionId.value, { persona_id: pid })
    personaId.value = res.data.persona_id
    systemPrompt.value = res.data.system_prompt
    showNotice('已切换人设')
  }

  async function send(text) {
    const content = (text || '').trim()
    if (!content || busy.value || !sessionId.value) return
    clearError()

    messages.value.push({
      id: `u-${Date.now()}`,
      role: 'user',
      content,
      createdAt: new Date().toISOString(),
      pending: false,
    })
    const assistant = {
      id: `a-${Date.now()}`,
      role: 'assistant',
      content: '',
      createdAt: new Date().toISOString(),
      pending: true,
    }
    messages.value.push(assistant)

    busy.value = true
    streaming.value = true
    controller = new AbortController()

    try {
      await api.chatStream(
        { session_id: sessionId.value, message: content },
        {
          onToken: (token) => {
            assistant.content += token
            assistant.pending = false
          },
          onDone: (data) => {
            if (data.reply) assistant.content = data.reply
            assistant.pending = false
            if (data.turn) turnCount.value = data.turn
          },
          onError: (err) => { throw err },
        },
        controller.signal,
      )
    } catch (err) {
      if (err.name === 'AbortError') {
        showNotice('已停止生成')
        if (!assistant.content) assistant.content = '（已停止生成）'
      } else if (err.isBusy) {
        showNotice(err.message || '正在生成中，请稍后再试')
        if (!assistant.content) assistant.content = '（本次未生成）'
      } else {
        error.value = err.message || '发送失败，请稍后重试'
        if (!assistant.content) assistant.content = '（生成失败）'
      }
    } finally {
      assistant.pending = false
      busy.value = false
      streaming.value = false
      controller = null
      await refreshStatus()
    }
  }

  function stop() {
    if (controller) controller.abort()
  }

  return {
    sessionId, messages, busy, streaming, status, version, model, ollama,
    turnCount, personas, personaId, systemPrompt, error, notice,
    voiceEnabled, settingsOpen, canSend,
    init, refreshStatus, loadPersonas, loadHistory, newSession, savePersona,
    selectPreset, send, stop, showNotice, clearError,
  }
})
