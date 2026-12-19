import axios from 'axios'

// 开发环境走 Vite /api 代理（5173 -> 8000）；生产环境由 8000 自身托管，同源
const baseURL = import.meta.env.VITE_API_BASE_URL || '/api/v1'

// Q12：业务错误统一 200 + code；Q2 特例锁忙用 423。
// validateStatus 全放行，所有响应都按 body.code 判定，避免 Axios 因非 2xx 直接抛错。
const http = axios.create({
  baseURL,
  timeout: 15000,
  headers: { 'Content-Type': 'application/json' },
  validateStatus: () => true,
})

export const BUSY_CODES = [1001, 2001]

function createError(code, message, data = null) {
  const err = new Error(message || '请求失败')
  err.code = Number(code)
  err.data = data
  err.isApiError = true
  err.isBusy = BUSY_CODES.includes(Number(code))
  return err
}

function normalize(payload) {
  if (!payload || typeof payload !== 'object' || !('code' in payload)) {
    throw createError(5000, '后端响应格式异常')
  }
  if (payload.code === 0) return payload
  throw createError(payload.code, payload.message, payload.data)
}

http.interceptors.response.use(
  (response) => normalize(response.data),
  (error) => {
    if (error.response?.data) return normalize(error.response.data)
    if (error.code === 'ECONNABORTED' || /timeout/i.test(error.message || '')) {
      throw createError(5001, '请求超时，请稍后重试')
    }
    throw createError(5001, '无法连接后端服务，请先运行 start_backend.bat')
  },
)

/** GET /api/v1/status */
export function fetchStatus() {
  return http.get('/status')
}

/** GET /api/v1/personas（Q6 预设人设） */
export function listPersonas() {
  return http.get('/personas')
}

/** POST /api/v1/session/create */
export function createSession(payload = {}) {
  return http.post('/session/create', payload)
}

/** GET /api/v1/session/{id}/history（Q7 刷新回填） */
export function fetchHistory(sessionId, limit = 200) {
  return http.get(`/session/${encodeURIComponent(sessionId)}/history`, { params: { limit } })
}

/** POST /api/v1/session/{id}/persona（Q6 保存到当前会话） */
export function updatePersona(sessionId, payload) {
  return http.post(`/session/${encodeURIComponent(sessionId)}/persona`, payload)
}

/** POST /api/v1/chat —— 非流式兜底通道 */
export function chat(payload) {
  return http.post('/chat', payload, { timeout: 300000 })
}

function parseFrame(frame) {
  let event = 'message'
  const dataLines = []
  for (const line of frame.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart())
    // 忽略注释行（: 开头）与 id/retry 字段
  }
  return { event, data: dataLines.join('\n') }
}

/**
 * POST /api/v1/chat/stream —— SSE 流式主路径（Q1）。
 * 用 fetch + ReadableStream，因为 EventSource 不支持 POST。
 * handlers: { onMeta, onToken, onDone, onError }
 * signal: AbortController.signal，用于「停止生成」中途取消。
 */
export async function chatStream(payload, handlers = {}, signal) {
  let response
  try {
    response = await fetch(`${baseURL}/chat/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify(payload),
      signal,
    })
  } catch (err) {
    if (err.name === 'AbortError') throw err
    throw createError(5001, '无法连接后端服务，请先运行 start_backend.bat')
  }

  if (!response.ok || !response.body) {
    let body = null
    try {
      body = await response.json()
    } catch {
      /* 非 JSON 响应 */
    }
    if (body && body.code !== 0) throw createError(body.code, body.message, body.data)
    throw createError(5001, `SSE 连接失败（HTTP ${response.status}）`)
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  let receivedDone = false

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let index
      while ((index = buffer.indexOf('\n\n')) !== -1) {
        const frame = buffer.slice(0, index)
        buffer = buffer.slice(index + 2)
        const { event, data } = parseFrame(frame)
        if (!event || event === 'message') continue
        let parsed = {}
        try {
          parsed = data ? JSON.parse(data) : {}
        } catch {
          continue
        }
        if (event === 'meta') handlers.onMeta?.(parsed)
        // V1.6：工具执行阶段的「正在查询…」轻量状态（复用 busy / streaming 状态机）
        else if (event === 'status') handlers.onStatus?.(parsed)
        else if (event === 'token') handlers.onToken?.(parsed.text || '')
        else if (event === 'done') {
          receivedDone = true
          handlers.onDone?.(parsed)
        } else if (event === 'error') {
          const err = createError(parsed.code || 5001, parsed.message || '生成失败')
          handlers.onError?.(err)
          throw err
        }
      }
    }
    // 兜底：流被服务端提前关闭且未收到 done（如代理缓冲）
    if (!receivedDone) {
      handlers.onError?.(createError(5001, '连接中断，请重新发送'))
    }
  } finally {
    try {
      reader.releaseLock()
    } catch {
      /* 已释放 */
    }
  }
}

// ---------------------------------------------------------------- V1.1 伴侣体系
/** GET /api/v1/profiles */
export function listProfiles() {
  return http.get('/profiles')
}

/** POST /api/v1/profiles */
export function createProfile(payload) {
  return http.post('/profiles', payload)
}

/** GET /api/v1/profiles/{id} */
export function getProfile(id) {
  return http.get(`/profiles/${encodeURIComponent(id)}`)
}

/** PUT /api/v1/profiles/{id} */
export function updateProfile(id, payload) {
  return http.put(`/profiles/${encodeURIComponent(id)}`, payload)
}

/** DELETE /api/v1/profiles/{id} */
export function deleteProfile(id) {
  return http.delete(`/profiles/${encodeURIComponent(id)}`)
}

/** GET /api/v1/persona-presets */
export function listPresets() {
  return http.get('/persona-presets')
}

/** POST /api/v1/persona-presets */
export function createPreset(payload) {
  return http.post('/persona-presets', payload)
}

/** PUT /api/v1/persona-presets/{id} */
export function updatePreset(id, payload) {
  return http.put(`/persona-presets/${encodeURIComponent(id)}`, payload)
}

/** DELETE /api/v1/persona-presets/{id} */
export function deletePreset(id) {
  return http.delete(`/persona-presets/${encodeURIComponent(id)}`)
}

/** POST /api/v1/persona-presets/reset */
export function resetPresets() {
  return http.post('/persona-presets/reset')
}

/** GET /api/v1/preset-companions/nearby?count=3 */
export function fetchNearby(count = 3) {
  return http.get('/preset-companions/nearby', { params: { count } })
}

/** POST /api/v1/preset-companions/{id}/add */
export function addPresetCompanion(id) {
  return http.post(`/preset-companions/${encodeURIComponent(id)}/add`)
}

// ---------------------------------------------------------------- 动态模型选择
/** GET /api/v1/models —— Ollama 已导入模型清单 + 当前生效模型 */
export function listModels() {
  return http.get('/models')
}

/** PUT /api/v1/models/current —— 切换当前模型（即时生效，无需重启） */
export function switchModel(model) {
  return http.put('/models/current', { model }, { timeout: 30000 })
}

/** GET /api/v1/settings?scope=&session_id= */
export function getSettings(scope = 'global', sessionId = '') {
  return http.get('/settings', { params: { scope, session_id: sessionId } })
}

/** PUT /api/v1/settings */
export function updateSettings(payload) {
  return http.put('/settings', payload)
}

/** GET /api/v1/sessions —— 三栏会话列表 */
export function listSessions() {
  return http.get('/sessions')
}

// ---------------------------------------------------------------- V1.2 用户档案
/** GET /api/v1/user/profile */
export function getUserProfile() {
  return http.get('/user/profile')
}

/** PUT /api/v1/user/profile —— 部分更新（name / nickname / gender / avatar / birthday / signature） */
export function updateUserProfile(payload) {
  return http.put('/user/profile', payload)
}

// ---------------------------------------------------------------- V1.4 发现 · 直播
/** GET /api/v1/live/config —— 发言窗口秒数等计时配置 */
export function liveConfig() {
  return http.get('/live/config')
}

/** GET /api/v1/live/rooms — 直播间卡片列表（全量，兼容旧逻辑） */
export function listLiveRooms() {
  return http.get('/live/rooms')
}

// ---- V1.4.2 直播间管理：新增 / 导入 / 导出 / 删除 ----
/** POST /api/v1/live/rooms —— 新增自定义直播间 */
export function createLiveRoom(payload) {
  return http.post('/live/rooms', payload)
}

/** GET /api/v1/live/rooms/export?ids= —— 导出选中直播间（留空导出全部） */
export function exportLiveRooms(ids = []) {
  return http.get('/live/rooms/export', {
    params: { ids: (ids || []).join(',') },
  })
}

/** POST /api/v1/live/rooms/import —— 导入（逐条 create | overwrite） */
export function importLiveRooms(rooms) {
  return http.post('/live/rooms/import', { rooms })
}

/** DELETE /api/v1/live/rooms/{id} —— 删除自定义直播间 */
export function deleteLiveRoom(id) {
  return http.delete(`/live/rooms/${encodeURIComponent(id)}`)
}

/** GET /api/v1/live/recommendations —— 每次推荐 9 个（V1.4.1，换一批重新随机） */
export function listLiveRecommendations(count = 9, exclude = []) {
  return http.get('/live/recommendations', {
    params: { count, exclude: (exclude || []).join(',') },
  })
}

/** GET /api/v1/live/rooms/{id} —— 详情（含 has_history / 好友标记 / 当前会话） */
export function getLiveRoom(id) {
  return http.get(`/live/rooms/${encodeURIComponent(id)}`)
}

/** POST /api/v1/live/rooms/{id}/enter —— 进入：new | resume */
export function enterLiveRoom(id, mode = 'new') {
  return http.post(`/live/rooms/${encodeURIComponent(id)}/enter`, { mode }, { timeout: 300000 })
}

/** POST /api/v1/live/rooms/{id}/round —— 用户发言 / 超时自动回复 */
export function liveRound(id, payload) {
  return http.post(`/live/rooms/${encodeURIComponent(id)}/round`, payload, { timeout: 300000 })
}

/** GET /api/v1/live/rooms/{id}/messages?session_id= */
export function liveMessages(id, sessionId, limit = 200) {
  return http.get(`/live/rooms/${encodeURIComponent(id)}/messages`, {
    params: { session_id: sessionId, limit },
  })
}

/** POST /api/v1/live/rooms/{id}/leave —— 退出（保留消息） */
export function leaveLiveRoom(id, sessionId) {
  return http.post(`/live/rooms/${encodeURIComponent(id)}/leave`, { session_id: sessionId })
}

/** GET /api/v1/live/rooms/{id}/settings —— 直播间设置读取 */
export function getLiveSettings(id) {
  return http.get(`/live/rooms/${encodeURIComponent(id)}/settings`)
}

/** PUT /api/v1/live/rooms/{id}/settings —— 直播间设置保存（部分更新，兼容只传数组） */
export function saveLiveSettings(id, payload) {
  const body = Array.isArray(payload) ? { reserved_fields: payload } : payload
  return http.put(`/live/rooms/${encodeURIComponent(id)}/settings`, body)
}

// ---------------------------------------------------------------- V1.6 伴侣能力
/** GET /api/v1/tools —— 工具清单 / 开关 / 联网配置 / 记忆与提醒 */
export function fetchTools() {
  return http.get('/tools')
}

/** PUT /api/v1/tools/{name} —— 切换单个工具开关 */
export function setToolEnabled(name, enabled) {
  return http.put(`/tools/${encodeURIComponent(name)}`, { enabled })
}

/** PUT /api/v1/tools/network —— 联网总闸与 API Key（不回显明文） */
export function saveNetworkConfig(payload) {
  return http.put('/tools/network', payload)
}

/** DELETE /api/v1/tools/memories/{id} —— 删除一条长期记忆 */
export function deleteMemory(id) {
  return http.delete(`/tools/memories/${encodeURIComponent(id)}`)
}

/** DELETE /api/v1/tools/reminders/{id} —— 删除一条本地提醒 */
export function deleteReminder(id) {
  return http.delete(`/tools/reminders/${encodeURIComponent(id)}`)
}

// ---------------------------------------------------------------- V1.7 发现 · 剧本杀
/** GET /api/v1/script/config —— 格式说明与数量 / 长度上限 */
export function scriptConfig() {
  return http.get('/script/config')
}

/** GET /api/v1/script/scripts —— 剧本列表（内置标记 / 存档标记 / 会话概要） */
export function listScripts() {
  return http.get('/script/scripts')
}

/** GET /api/v1/script/scripts/{id} —— 剧本详情（完整定义） */
export function getScript(id) {
  return http.get(`/script/scripts/${encodeURIComponent(id)}`)
}

/** POST /api/v1/script/scripts —— 新建自定义剧本 */
export function createScript(payload) {
  return http.post('/script/scripts', payload)
}

/** PUT /api/v1/script/scripts/{id} —— 编辑自定义剧本（内置拒绝 1002） */
export function updateScript(id, payload) {
  return http.put(`/script/scripts/${encodeURIComponent(id)}`, payload)
}

/** DELETE /api/v1/script/scripts/{id} —— 删除自定义剧本 */
export function deleteScript(id) {
  return http.delete(`/script/scripts/${encodeURIComponent(id)}`)
}

/** GET /api/v1/script/scripts/export?ids= —— 导出 chatbuddy.script/v1（留空导出全部） */
export function exportScripts(ids = []) {
  return http.get('/script/scripts/export', {
    params: { ids: (ids || []).join(',') },
  })
}

/** POST /api/v1/script/scripts/import —— 导入（整体文件，逐条 mode / target_id） */
export function importScripts(payload) {
  return http.post('/script/scripts/import', payload)
}

/** POST /api/v1/script/scripts/{id}/enter —— 进入：new | resume */
export function enterScript(id, mode = 'new') {
  return http.post(`/script/scripts/${encodeURIComponent(id)}/enter`, { mode }, { timeout: 300000 })
}

/** POST /api/v1/script/scripts/{id}/round —— 下一轮：option_a | option_b | free */
export function scriptRound(id, payload) {
  return http.post(`/script/scripts/${encodeURIComponent(id)}/round`, payload, { timeout: 300000 })
}

/** POST /api/v1/script/scripts/{id}/system —— V1.7.1 场外系统提问（不推进剧情） */
export function scriptSystem(id, payload) {
  return http.post(`/script/scripts/${encodeURIComponent(id)}/system`, payload, { timeout: 300000 })
}

/** GET /api/v1/script/scripts/{id}/messages?session_id= —— 当前会话历史 */
export function scriptMessages(id, sessionId, limit = 200) {
  return http.get(`/script/scripts/${encodeURIComponent(id)}/messages`, {
    params: { session_id: sessionId, limit },
  })
}

/** POST /api/v1/script/scripts/{id}/leave —— 退出（关闭会话、保留消息） */
export function leaveScript(id, sessionId) {
  return http.post(`/script/scripts/${encodeURIComponent(id)}/leave`, { session_id: sessionId })
}

export default http
