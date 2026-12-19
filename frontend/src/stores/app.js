import { defineStore } from 'pinia'
import { computed, reactive, ref, watch } from 'vue'
import * as api from '../api'

const SESSION_KEY = 'chatbuddy.session_id'
const HIDDEN_KEY = 'chatbuddy.hidden_sessions'

// V1.2 补丁 T1.39：被隐藏的会话 id 列表（仅影响列表可见性，不动后端数据）
function readHiddenSessions() {
  try {
    const raw = JSON.parse(localStorage.getItem(HIDDEN_KEY) || '[]')
    return Array.isArray(raw) ? raw.filter((id) => typeof id === 'string') : []
  } catch { return [] }
}

/**
 * 全局应用状态（V1.1）。
 * V1.0 的会话 / 消息 / SSE 发送逻辑完整保留，保证回归零回退；
 * V1.1 新增多伴侣档案、性格预设、附近的人、会话列表、两层配置与三栏路由状态。
 */
export const useAppStore = defineStore('app', () => {
  // ------------------------------------------------------------ V1.0 状态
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

  // ------------------------------------------------------------ V1.1 状态
  const profiles = ref([])
  const presets = ref([])
  const sessions = ref([])
  const nearby = ref([])
  const settingsData = ref({ config: {}, effective: {} })
  const activeNav = ref('chat') // chat | contacts | discover | settings
  const contentRoute = ref('empty') // chat | profile | add | nearby | settings | discover | empty
  const selectedProfileId = ref('')
  const currentProfile = ref(null) // 当前会话绑定的伴侣 { id, name, avatar }
  const mobileView = ref('list') // list | content（窄屏单栏逐级切换）
  const unread = ref({})
  const searchQuery = ref('')
  let leaveGuard = null // 详情面板「未保存离开」守卫

  // ------------------------------------------------------------ V1.2 状态
  const userProfile = ref(null) // 用户档案 { name, nickname, gender, avatar, birthday, age, signature }
  const hiddenSessionIds = ref(readHiddenSessions()) // T1.39：从列表移除但保留聊天记录的会话
  const discoverTab = ref('live') // T1.40：发现页当前项目 live | moments

  // ------------------------------------------------------------ V1.4 发现 · 直播
  const liveRooms = ref([]) // V1.4.1：当前推荐批次的 3 个直播间
  const liveRoom = ref(null) // 当前直播间详情
  const liveSessionId = ref('')
  const liveMessages = ref([])
  const liveBusy = ref(false)
  const liveView = ref('list') // list | room | settings（V1.4.1）
  const liveWindowSeconds = ref(180)
  const liveCountdown = ref(0)
  const liveHasHistory = ref(false)
  const liveChoiceOpen = ref(false) // 退出重进：新开 / 续播 选择弹层
  const liveSettingsOpen = ref(false) // 旧版设置弹层标记（V1.4.1 改为独立页面，保留兼容）
  const liveBatchId = ref('') // 当前推荐批次
  const liveError = ref('')
  // V1.4.2：直播间管理（新增 / 导入 / 导出 / 删除）
  const liveSettingsMode = ref('edit') // edit | create
  const liveAllRooms = ref([]) // 全量直播间（导入查重、导出勾选用）
  const liveManagerOpen = ref(false) // 导出 / 管理弹层
  const liveImportOpen = ref(false) // 导入预览弹层
  const liveImportItems = ref([]) // 待导入条目（含冲突决策）
  const liveImportFileName = ref('')
  let liveTimer = null
  let liveDeadline = 0

  // ------------------------------------------------------------ 动态模型选择
  const modelList = ref([]) // Ollama /api/tags 已导入模型
  const modelDefault = ref('') // .env 默认 tag，用于一键回退
  const ollamaReachable = ref(false)
  const switchingModel = ref(false)

  // ------------------------------------------------------------ V1.6 伴侣能力
  const toolsData = ref({ tools: [], memories: [], reminders: [], network: {}, tools_enabled: true })
  const querying = ref(false) // 工具执行阶段的「正在查询…」提示
  const toolsBusy = ref(false)

  // ------------------------------------------------------------ V1.7 发现 · 剧本杀
  const scriptConfig = ref({})
  const scripts = ref([]) // 剧本卡片列表
  const scriptDetail = ref(null) // 当前剧本详情（含完整定义）
  const scriptSession = ref(null) // 当前游玩会话概要（阶段 / 线索 / 结局）
  const scriptMessages = ref([]) // 当前会话消息
  const scriptBusy = ref(false)
  const scriptHintBusy = ref(false) // V1.7.1：系统提示生成中（与剧情轮次区分状态文案）
  // V1.7.1 剧本级「系统」设定：从剧本详情读取，旧数据兜底为出厂默认
  const scriptSystem = computed(() => {
    const base = {
      enabled: true, name: '系统', description: '',
      capabilities: '', restrictions: '', prompt: '',
    }
    const raw = scriptDetail.value?.system
    if (!raw || typeof raw !== 'object') return base
    return { ...base, ...raw, enabled: raw.enabled !== false, name: raw.name || '系统' }
  })
  const scriptView = ref('list') // list | play | editor
  const scriptEditorMode = ref('create') // create | edit
  const scriptEditorDraft = ref(null) // 编辑器草稿（chatbuddy.script/v1 单条目）
  const scriptEditorDirty = ref(false)
  const scriptImportOpen = ref(false)
  const scriptImportItems = ref([])
  const scriptImportFileName = ref('')
  const scriptManagerOpen = ref(false) // 导出 / 删除弹层
  const scriptChoiceOpen = ref(false) // 退出重进：新开 / 续玩
  const scriptPendingId = ref('')
  // 进入剧本（新开 / 续玩 / 重新开始）期间的加载态：整段只发一次请求，遮罩挡住重复点击
  const scriptEntering = ref(false)
  const scriptEnterProgress = ref(0)
  const scriptEnterStage = ref('')
  let scriptEnterTimer = null
  const scriptError = ref('')
  const scriptOptions = ref([]) // 当前轮 A/B 动态选项
  const scriptEnding = ref(null) // 结局块
  let controller = null
  let noticeTimer = null

  const canSend = computed(() => !busy.value && !!sessionId.value && status.value !== 'offline')
  const defaultProfile = computed(() => profiles.value.find((p) => p.is_default) || null)
  const selectedProfile = computed(
    () => profiles.value.find((p) => p.id === selectedProfileId.value) || null,
  )
  const activeSession = computed(
    () => sessions.value.find((s) => s.id === sessionId.value) || null,
  )

  function showNotice(text) {
    notice.value = text
    if (noticeTimer) clearTimeout(noticeTimer)
    noticeTimer = setTimeout(() => { notice.value = '' }, 3200)
  }

  // ------------------------------------------------------------ T1.39 会话隐藏
  function isHidden(id) { return !!id && hiddenSessionIds.value.includes(id) }
  function persistHidden() {
    try { localStorage.setItem(HIDDEN_KEY, JSON.stringify(hiddenSessionIds.value)) } catch { /* 隐私模式下忽略 */ }
  }
  function unhideSession(id) {
    if (!isHidden(id)) return false
    hiddenSessionIds.value = hiddenSessionIds.value.filter((item) => item !== id)
    persistHidden()
    return true
  }

  function setSession(id) {
    sessionId.value = id
    localStorage.setItem(SESSION_KEY, id)
  }

  function clearError() { error.value = '' }

  function registerLeaveGuard(fn) { leaveGuard = fn }
  function clearLeaveGuard() { leaveGuard = null }
  async function canLeave() {
    if (!leaveGuard) return true
    return await leaveGuard()
  }

  // ------------------------------------------------------------ 加载器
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

  async function loadModels() {
    try {
      const res = await api.listModels()
      const d = res.data || {}
      modelList.value = d.models || []
      modelDefault.value = d.default || ''
      ollamaReachable.value = !!d.ollama_reachable
      if (d.current) model.value = d.current
    } catch {
      modelList.value = []
      ollamaReachable.value = false
    }
  }

  async function switchModel(name) {
    switchingModel.value = true
    try {
      const res = await api.switchModel(name)
      const next = res.data?.current || name
      model.value = next
      showNotice(`已切换为 ${next}${res.data?.old_unloaded ? '，旧模型已卸载' : ''}`)
      await Promise.all([loadModels(), refreshStatus()])
    } finally {
      switchingModel.value = false
    }
  }

  async function loadPersonas() {
    try {
      const res = await api.listPersonas()
      personas.value = res.data?.personas || []
    } catch { personas.value = [] }
  }

  async function loadProfiles() {
    try {
      const res = await api.listProfiles()
      profiles.value = res.data?.profiles || []
    } catch { profiles.value = [] }
  }

  async function loadPresets() {
    try {
      const res = await api.listPresets()
      presets.value = res.data?.presets || []
    } catch { presets.value = [] }
  }

  async function loadSessions() {
    try {
      const res = await api.listSessions()
      sessions.value = res.data?.sessions || []
    } catch { sessions.value = [] }
  }

  async function loadSettings(scope = 'global') {
    try {
      const res = await api.getSettings(scope, scope === 'session' ? sessionId.value : '')
      settingsData.value = res.data || { config: {}, effective: {} }
    } catch { settingsData.value = { config: {}, effective: {} } }
  }

  async function loadNearby(count = 3) {
    try {
      const res = await api.fetchNearby(count)
      nearby.value = res.data?.companions || []
    } catch { nearby.value = [] }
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
    currentProfile.value = data.profile || null
  }

  // ------------------------------------------------------------ V1.2 用户档案
  async function loadUserProfile() {
    try {
      const res = await api.getUserProfile()
      userProfile.value = res.data || null
    } catch { userProfile.value = null }
  }

  async function saveUserProfile(payload) {
    const res = await api.updateUserProfile(payload)
    userProfile.value = res.data || null
    // 昵称变更会重编译全部会话的 system_prompt：刷新当前会话与列表
    await Promise.all([loadSessions(), sessionId.value ? loadHistory().catch(() => {}) : null])
    return res.data
  }

  // ------------------------------------------------------------ 导航与路由
  async function switchNav(nav) {
    if (!(await canLeave())) return
    clearLeaveGuard()
    if (nav !== 'discover') { resetLive(); resetScript() } // T1.45：离开发现页停直播计时器 / 清剧本状态
    activeNav.value = nav
    mobileView.value = 'list'
    searchQuery.value = ''
    if (nav === 'chat') {
      contentRoute.value = sessionId.value ? 'chat' : 'empty'
    } else if (nav === 'settings') {
      contentRoute.value = 'settings'
      await loadSettings('global')
    } else if (nav === 'discover') {
      contentRoute.value = 'discover'
    } else {
      // 通讯录：保留已打开的详情 / 添加 / 附近的人，否则显示空态
      if (!['profile', 'add', 'nearby'].includes(contentRoute.value)) {
        contentRoute.value = 'empty'
      }
    }
  }

  async function openChat() {
    if (!(await canLeave())) return
    clearLeaveGuard()
    activeNav.value = 'chat'
    contentRoute.value = sessionId.value ? 'chat' : 'empty'
    mobileView.value = 'content'
  }

  async function selectSession(id) {
    if (!(await canLeave())) return
    clearLeaveGuard()
    unhideSession(id) // T1.39：重新打开即恢复列表显示
    setSession(id)
    unread.value = { ...unread.value, [id]: 0 }
    activeNav.value = 'chat'
    contentRoute.value = 'chat'
    mobileView.value = 'content'
    error.value = ''
    try { await loadHistory() } catch (err) { showNotice(err.message || '会话加载失败') }
    await loadSettings('session')
  }

  async function openProfile(id) {
    if (!(await canLeave())) return
    clearLeaveGuard()
    activeNav.value = 'contacts'
    selectedProfileId.value = id
    contentRoute.value = 'profile'
    mobileView.value = 'content'
  }

  async function openAdd() {
    if (!(await canLeave())) return
    clearLeaveGuard()
    activeNav.value = 'contacts'
    contentRoute.value = 'add'
    mobileView.value = 'content'
  }

  async function openNearby() {
    if (!(await canLeave())) return
    clearLeaveGuard()
    activeNav.value = 'contacts'
    contentRoute.value = 'nearby'
    mobileView.value = 'content'
    await loadNearby(3)
  }

  async function openSettings() {
    if (!(await canLeave())) return
    clearLeaveGuard()
    activeNav.value = 'settings'
    contentRoute.value = 'settings'
    mobileView.value = 'content'
    await loadSettings('global')
  }

  /**
   * V1.2 补丁 T1.40：打开「发现」页（左右分栏，与聊天页同构）。
   * 从其它栏目进入时默认选中第一个项目「直播」；已在发现页则保留当前选择。
   */
  async function openDiscover() {
    if (!(await canLeave())) return
    clearLeaveGuard()
    if (activeNav.value !== 'discover') discoverTab.value = 'live'
    activeNav.value = 'discover'
    contentRoute.value = 'discover'
    searchQuery.value = ''
    mobileView.value = 'list'
    resetLive() // T1.45：重新进入发现页时清理上一轮直播计时器
    resetScript()
  }

  /** T1.40：切换发现页项目，窄屏同时切到内容栏（桌面端无影响）。V1.7 增剧本杀分支。 */
  function selectDiscoverTab(tab) {
    if (tab === 'live') resetScript() // 离开剧本杀项目即清游玩状态
    else if (tab === 'script') resetLive() // 离开直播项目即停计时、关会话
    else { resetLive(); resetScript() }
    discoverTab.value = tab
    activeNav.value = 'discover'
    contentRoute.value = 'discover'
    mobileView.value = 'content'
  }

  function backToList() { mobileView.value = 'list' }

  // ------------------------------------------------------------ V1.4 发现 · 直播
  function stopLiveTimer() {
    if (liveTimer) clearInterval(liveTimer)
    liveTimer = null
    liveDeadline = 0
    liveCountdown.value = 0
  }

  /** 每轮主播消息到达后重置发言窗口；归零触发超时自动轮。 */
  function startLiveTimer(seconds) {
    stopLiveTimer()
    const span = Math.max(2, Number(seconds) || liveWindowSeconds.value || 180)
    liveWindowSeconds.value = span
    liveDeadline = Date.now() + span * 1000
    liveCountdown.value = span
    liveTimer = setInterval(() => {
      const left = Math.max(0, Math.ceil((liveDeadline - Date.now()) / 1000))
      liveCountdown.value = left
      if (left <= 0 && !liveBusy.value) {
        stopLiveTimer()
        autoLiveRound().catch(() => {})
      }
    }, 250)
  }

  function liveRoomId() { return liveRoom.value?.id || '' }

  /** V1.4.1：加载一批推荐（默认 9 个）；exclude 为上一批 id，用于「换一批」。 */
  async function loadLiveRooms(exclude = []) {
    try {
      const [cfgRes, roomsRes] = await Promise.all([
        api.liveConfig(),
        api.listLiveRecommendations(9, exclude),
      ])
      liveWindowSeconds.value = Number(cfgRes.data?.window_seconds) || 180
      liveRooms.value = roomsRes.data?.rooms || []
      liveBatchId.value = roomsRes.data?.batch_id || ''
    } catch {
      liveRooms.value = []
      liveBatchId.value = ''
    }
  }

  /** 换一批：把当前这一批 id 作为 exclude，让后端重新随机抽一批。 */
  function refreshLiveRooms() {
    const exclude = liveRooms.value.map((room) => room.id).filter(Boolean)
    return loadLiveRooms(exclude)
  }

  /** 点击卡片：有历史则弹「新开 / 续播」，无历史直接新开。 */
  async function openLiveRoom(id) {
    liveError.value = ''
    try {
      const res = await api.getLiveRoom(id)
      liveRoom.value = res.data
      liveHasHistory.value = Boolean(res.data?.has_history)
      if (liveHasHistory.value) {
        liveChoiceOpen.value = true
        liveView.value = 'list'
        mobileView.value = 'content'
        return { needChoice: true }
      }
      await enterLiveRoom(id, 'new')
      return { needChoice: false }
    } catch (err) {
      liveError.value = err.message || '直播间加载失败'
      showNotice(liveError.value)
      return { needChoice: false }
    }
  }

  async function enterLiveRoom(id, mode = 'new') {
    liveChoiceOpen.value = false
    liveBusy.value = true
    stopLiveTimer()
    liveError.value = ''
    try {
      const res = await api.enterLiveRoom(id, mode)
      const data = res.data || {}
      liveSessionId.value = data.session?.id || ''
      liveMessages.value = data.messages || []
      liveWindowSeconds.value = Number(data.window_seconds) || liveWindowSeconds.value
      liveView.value = 'room'
      activeNav.value = 'discover'
      contentRoute.value = 'discover'
      discoverTab.value = 'live'
      mobileView.value = 'content'
      if (!data.skipped) startLiveTimer(liveWindowSeconds.value)
      return true
    } catch (err) {
      liveError.value = err.message || '进入直播间失败'
      showNotice(liveError.value)
      return false
    } finally {
      liveBusy.value = false
    }
  }

  /**
   * 用户发言：先把用户这条气泡「乐观」上屏，再去请求下一轮。
   * 主播这一轮生成要几秒到几十秒，不能让用户盯着空屏等——发言即上屏，
   * 拿到响应后用服务端 messages 覆盖（用户那条会被真实记录替换）。
   */
  async function sendLiveRound(message) {
    const text = (message || '').trim()
    if (!text || liveBusy.value || !liveSessionId.value) return false
    stopLiveTimer()
    liveBusy.value = true
    liveError.value = ''
    const pendingIndex = liveMessages.value.length
    liveMessages.value = [
      ...liveMessages.value,
      {
        role: 'user', content: text, trigger: 'user', round_no: 0,
        created_at: new Date().toISOString(), pending: true, failed: false,
      },
    ]
    try {
      const res = await api.liveRound(liveRoomId(), {
        session_id: liveSessionId.value, trigger: 'user', message: text,
      })
      const data = res.data || {}
      if (Array.isArray(data.messages)) liveMessages.value = data.messages
      else if (data.message) liveMessages.value.push(data.message)
      startLiveTimer(Number(data.window_seconds) || liveWindowSeconds.value)
      return true
    } catch (err) {
      // 没送达：气泡保留但标注失败，用户能看到自己说了什么、也知道没发出去
      const item = liveMessages.value[pendingIndex]
      if (item && item.pending) {
        item.pending = false
        item.failed = true
      }
      liveError.value = err.message || '发言失败'
      showNotice(liveError.value)
      startLiveTimer(liveWindowSeconds.value) // 失败也继续窗口，避免循环卡死
      return false
    } finally {
      liveBusy.value = false
    }
  }

  /** 超时自动轮：以上一轮弹幕为触发上下文（D19）。 */
  async function autoLiveRound() {
    if (liveBusy.value || !liveSessionId.value || liveView.value !== 'room') return false
    liveBusy.value = true
    try {
      const res = await api.liveRound(liveRoomId(), {
        session_id: liveSessionId.value, trigger: 'timeout', message: '',
      })
      const data = res.data || {}
      if (Array.isArray(data.messages)) liveMessages.value = data.messages
      else if (data.message) liveMessages.value.push(data.message)
      // skipped（无弹幕 / 锁忙）也要重置窗口，保持循环直到退出
      startLiveTimer(Number(data.window_seconds) || liveWindowSeconds.value)
      return true
    } catch (err) {
      startLiveTimer(liveWindowSeconds.value)
      return false
    } finally {
      liveBusy.value = false
    }
  }

  /** 退出直播间：停计时、关会话、保留消息，回到卡片列表。 */
  async function leaveLiveRoom() {
    stopLiveTimer()
    const id = liveRoomId()
    const sid = liveSessionId.value
    if (id && sid) {
      try { await api.leaveLiveRoom(id, sid) } catch { /* 退出不阻断返回 */ }
    }
    liveView.value = 'list'
    liveSessionId.value = ''
    liveMessages.value = []
    mobileView.value = 'list'
    await loadLiveRooms()
  }

  /** 打开直播间设置页（V1.4.1）。 */
  function openLiveRoomSettings() {
    if (!liveRoom.value?.id) return
    liveSettingsMode.value = 'edit'
    liveView.value = 'settings'
    mobileView.value = 'content'
  }

  /** 从设置页返回直播间。 */
  function closeLiveRoomSettings() {
    if (liveView.value !== 'settings') return
    if (liveSettingsMode.value === 'create') {
      // 新建取消：回到列表，清掉本次草稿
      liveSettingsMode.value = 'edit'
      liveRoom.value = null
      liveView.value = 'list'
      return
    }
    liveView.value = 'room'
  }

  // ------------------------------------------------------------ V1.4.2 直播间管理
  /** 新建直播间：复用设置页，mode=create 时保存走 POST /live/rooms。 */
  function startCreateLiveRoom() {
    liveRoom.value = { id: '', name: '', is_new: true }
    liveSettingsMode.value = 'create'
    liveView.value = 'settings'
    mobileView.value = 'content'
  }

  async function createLiveRoom(payload) {
    try {
      const res = await api.createLiveRoom(payload)
      const room = res.data || {}
      showNotice(`「${room.name}」已创建，正在开场…`)
      liveSettingsMode.value = 'edit'
      liveRoom.value = room
      liveView.value = 'list'
      await loadLiveRooms()
      await enterLiveRoom(room.id, 'new')
      return true
    } catch (err) {
      showNotice(err.message || '直播间创建失败')
      return false
    }
  }

  /** 全量直播间（不做推荐抽样），用于导入查重与导出勾选。 */
  async function loadAllLiveRooms() {
    try {
      const res = await api.listLiveRooms()
      liveAllRooms.value = res.data?.rooms || []
    } catch {
      liveAllRooms.value = []
    }
    return liveAllRooms.value
  }

  async function exportLiveRooms(ids = []) {
    try {
      const res = await api.exportLiveRooms(ids)
      return res.data || null
    } catch (err) {
      showNotice(err.message || '导出失败')
      return null
    }
  }

  async function importLiveRooms(items) {
    try {
      const res = await api.importLiveRooms(items)
      const data = res.data || {}
      const created = (data.created || []).length
      const overwritten = (data.overwritten || []).length
      showNotice(`导入完成：新建 ${created} 个${overwritten ? `，覆盖 ${overwritten} 个` : ''}`)
      await Promise.all([loadLiveRooms(), loadAllLiveRooms()])
      return data
    } catch (err) {
      showNotice(err.message || '导入失败')
      return null
    }
  }

  async function deleteLiveRoom(id) {
    try {
      const room = liveAllRooms.value.find((item) => item.id === id)
      await api.deleteLiveRoom(id)
      showNotice(`已删除「${room?.name || '直播间'}」`)
      await Promise.all([loadLiveRooms(), loadAllLiveRooms()])
      return true
    } catch (err) {
      showNotice(err.message || '删除失败')
      return false
    }
  }

  /** 读取直播间设置（设置页初始化用）。 */
  async function loadLiveRoomSettings(id = liveRoomId()) {
    if (!id) return null
    try {
      const res = await api.getLiveSettings(id)
      const data = res.data || null
      if (data && liveRoom.value) Object.assign(liveRoom.value, data)
      return data
    } catch (err) {
      showNotice(err.message || '直播间设置读取失败')
      return null
    }
  }

  /** 保存直播间设置：新增模式走创建接口，编辑模式走部分更新。 */
  async function saveLiveRoomSettings(payload) {
    const body = Array.isArray(payload) ? { reserved_fields: payload } : payload
    if (liveSettingsMode.value === 'create') return createLiveRoom(body)
    const id = liveRoomId()
    if (!id) return false
    try {
      const res = await api.saveLiveSettings(id, body)
      if (liveRoom.value && res.data) Object.assign(liveRoom.value, res.data)
      showNotice('直播间设置已保存（下一轮生效）')
      return true
    } catch (err) {
      showNotice(err.message || '设置保存失败')
      return false
    }
  }

  /** 离开发现页 / 切换项目时清理直播状态，避免计时器后台空转。 */
  function resetLive() {
    stopLiveTimer()
    liveView.value = 'list'
    liveChoiceOpen.value = false
    liveSettingsOpen.value = false
    liveSettingsMode.value = 'edit'
    liveManagerOpen.value = false
    liveImportOpen.value = false
    liveImportItems.value = []
    liveSessionId.value = ''
    liveMessages.value = []
    liveRoom.value = null
    liveBatchId.value = ''
  }

  // ------------------------------------------------------------ 会话
  /**
   * 发起 / 打开某伴侣的会话。V1.2 起同一伴侣只有一个会话：后端幂等返回现有会话，
   * 返回 { reused, session_id }；被守卫拦截或忙碌时返回 null，调用方不再弹「已新建」。
   */
  async function newSession(profileId = '') {
    if (busy.value) {
      showNotice('请等待当前回复完成')
      return null
    }
    if (!(await canLeave())) return null
    clearLeaveGuard()
    const target = profileId || defaultProfile.value?.id || ''
    const res = await api.createSession({ profile_id: target || undefined })
    const data = res.data || {}
    const reused = Boolean(data.reused)
    unhideSession(data.session_id) // T1.39：重新发起会话 = 取消隐藏，列表恢复
    setSession(data.session_id)
    personaId.value = data.persona_id || 'default'
    systemPrompt.value = data.system_prompt || ''
    const found = profiles.value.find((p) => p.id === (data.profile_id || target))
    currentProfile.value = found
      ? { id: found.id, name: found.name, avatar: found.avatar }
      : null
    error.value = ''
    activeNav.value = 'chat'
    contentRoute.value = 'chat'
    mobileView.value = 'content'
    if (reused) {
      // 现有会话：回填历史，而不是清空
      await loadHistory()
    } else {
      messages.value = []
    }
    await Promise.all([loadSessions(), loadSettings('session')])
    return { reused, sessionId: data.session_id }
  }

  /**
   * V1.2 补丁 T1.39：隐藏当前会话（微信「不显示该聊天」语义）。
   * 只从会话列表移除，不删除 / 修改任何聊天记录与后端会话数据；
   * 隐藏状态存 localStorage，刷新后仍保持；在通讯录或「+」重新打开时自动恢复。
   */
  function hideCurrentSession() {
    if (busy.value) { showNotice('请等待当前回复完成'); return false }
    const id = sessionId.value
    if (!id) return false
    if (!isHidden(id)) {
      hiddenSessionIds.value = [...hiddenSessionIds.value, id]
      persistHidden()
    }
    setSession('')
    messages.value = []
    currentProfile.value = null
    error.value = ''
    activeNav.value = 'chat'
    contentRoute.value = 'empty'
    mobileView.value = 'list'
    showNotice('已隐藏该会话，聊天记录保留；可在通讯录重新打开')
    return true
  }

  // ------------------------------------------------------------ 伴侣 / 预设 / 配置
  async function addProfile(payload) {
    const res = await api.createProfile(payload)
    await loadProfiles()
    showNotice(`已添加伴侣「${res.data.name}」`)
    return res.data
  }

  async function saveProfile(id, payload) {
    const res = await api.updateProfile(id, payload)
    await Promise.all([loadProfiles(), loadSessions()])
    showNotice('伴侣档案已保存')
    return res.data
  }

  async function removeProfile(id) {
    if (busy.value) { showNotice('请等待当前回复完成'); return }
    const res = await api.deleteProfile(id)
    clearLeaveGuard()
    const deletedIds = res.data?.deleted_session_ids || []
    await Promise.all([loadProfiles(), loadSessions()])
    contentRoute.value = 'empty'
    selectedProfileId.value = ''
    // 2026-11-30：删除伴侣时其会话与聊天记录一并删除。若当前正停在已删会话，清空并回到空态。
    if (deletedIds.includes(sessionId.value)) {
      sessionId.value = ''
      localStorage.removeItem(SESSION_KEY)
      messages.value = []
    } else if (sessionId.value && sessions.value.some((s) => s.id === sessionId.value)) {
      try { await loadHistory() } catch { /* 会话可能被清理 */ }
    }
    const purged = res.data?.deleted_messages ?? 0
    showNotice(`已删除伴侣及其聊天记录（清除 ${purged} 条消息）`)
  }

  async function addFromPreset(id) {
    const res = await api.addPresetCompanion(id)
    await loadProfiles()
    if (res.data?.already_added) showNotice('这位伴侣已经添加过了')
    else showNotice(`已添加「${res.data.profile.name}」到通讯录`)
    return res.data
  }

  async function saveSettings(payload, scope = 'global') {
    const body = { scope, ...payload }
    if (scope === 'session') body.session_id = sessionId.value
    await api.updateSettings(body)
    await loadSettings(scope)
    showNotice(scope === 'global' ? '全局默认配置已保存' : '当前会话配置已保存')
  }

  async function createPreset(payload) {
    await api.createPreset(payload)
    await loadPresets()
    showNotice('已新增自定义性格')
  }

  async function removePreset(id) {
    await api.deletePreset(id)
    await Promise.all([loadPresets(), loadProfiles()])
    showNotice('已删除自定义性格')
  }

  async function restorePresets() {
    await api.resetPresets()
    await Promise.all([loadPresets(), loadProfiles()])
    showNotice('已恢复默认性格预设')
  }

  // ------------------------------------------------------------ V1.6 伴侣能力（T1.69 / T1.70）
  async function loadTools() {
    const resp = await api.fetchTools()
    toolsData.value = resp.data || toolsData.value
    return toolsData.value
  }

  async function toggleTool(name, enabled) {
    toolsBusy.value = true
    try {
      await api.setToolEnabled(name, enabled)
      await loadTools()
      showNotice(`已${enabled ? '开启' : '关闭'}该能力`)
    } finally {
      toolsBusy.value = false
    }
  }

  async function saveNetwork(payload) {
    toolsBusy.value = true
    try {
      await api.saveNetworkConfig(payload)
      await loadTools()
      showNotice('联网能力设置已保存')
    } finally {
      toolsBusy.value = false
    }
  }

  async function removeMemory(id) {
    await api.deleteMemory(id)
    await loadTools()
    showNotice('已删除该条记忆')
  }

  async function removeReminder(id) {
    await api.deleteReminder(id)
    await loadTools()
    showNotice('已删除该条提醒')
  }

  // ------------------------------------------------------------ V1.7 发现 · 剧本杀（T1.76 / D44）
  const DEFAULT_GM_PROMPT = '你是本剧本的主持人兼旁白，同时扮演 roles 中全部 NPC；旁白一律用第二人称「你」叙述。\n\n【每轮输出】严格输出一个 JSON 对象，含六个键：narration、dialogues、options（固定 2 项，option_id 分别为 a 和 b）、clue_updates、stage_advance（stay / next / ending:<结局 id>）、ending（非结局轮为空对象）。不要输出 JSON 之外的解释文字。\n\n【A/B 选项】两项必须是用户此刻可做的两个互不相同的行动或追问，贴合当前 stage 的 goal，≤30 字，不剧透 secret、不与上一轮重复。C 输入框由前端恒定提供，你不生成第三项。\n\n【推进】当前阶段 goal 达成且本阶段至少发出 1 条线索后才置 next，否则 stay；不得越级；只有最后阶段可置 ending:<id>，判定依据 endings.condition。单阶段达到 max_rounds 时收敛并推进。\n\n【风格】中文、克制，旁白每段 ≤120 字；不替用户做决定、不剧透真相、不提及剧本格式或模型本身。'

  function emptyScriptDefinition() {
    return {
      title: '', genre: '悬疑 / 推理', cover: '🎭', summary: '', author: '',
      difficulty: '入门', player_role: '', opening: '', gm_prompt: DEFAULT_GM_PROMPT,
      roles: [],
      stages: [{ id: 's1', title: '第一阶段', setting: '', goal: '', narration: '', max_rounds: 6, clue_ids: [] }],
      clues: [], endings: [{ id: 'e1', title: '结局一', narration: '', condition: '' }], sort: 0,
    }
  }

  async function loadScriptConfig() {
    try {
      const res = await api.scriptConfig()
      scriptConfig.value = res.data || {}
    } catch { scriptConfig.value = {} }
  }

  async function loadScripts() {
    try {
      const res = await api.listScripts()
      scripts.value = res.data?.scripts || []
    } catch { scripts.value = [] }
    return scripts.value
  }

  /** 从当前会话最后一条旁白消息里取出 A/B 选项与结局块。 */
  function syncScriptRound() {
    const reversed = [...scriptMessages.value].reverse()
    const last = reversed.find((m) => m.role === 'narrator' && m.payload)
    scriptOptions.value = last?.payload?.options || []
    const endingMsg = reversed.find((m) => m.role === 'system' && m.payload)
    scriptEnding.value = scriptSession.value?.status === 'finished'
      ? (endingMsg?.payload || last?.payload?.ending || null)
      : null
  }

  /**
   * 进入剧本是一次 HTTP 请求（含模型生成首轮，约 3~10 秒），后端不提供真实进度；
   * 这里按时间做平滑渐进 + 阶段文案，请求返回时收尾到 100%。
   * 遮罩与 scriptEntering 守卫共同阻止用户重复点击进入。
   */
  function startScriptEnterProgress(mode = 'new') {
    stopScriptEnterProgress()
    scriptEntering.value = true
    scriptEnterProgress.value = 5
    const resuming = mode === 'resume'
    const preparing = resuming ? '正在读取上次的游玩记录…' : '正在准备剧本与角色…'
    scriptEnterStage.value = preparing
    const startedAt = Date.now()
    scriptEnterTimer = setInterval(() => {
      const elapsed = (Date.now() - startedAt) / 1000
      const pct = Math.min(92, 5 + 87 * (1 - Math.exp(-elapsed / 4)))
      scriptEnterProgress.value = Math.max(scriptEnterProgress.value, Math.round(pct))
      if (resuming) {
        scriptEnterStage.value = elapsed < 2 ? preparing : '正在恢复阶段、线索与对话…'
        return
      }
      if (elapsed < 2) scriptEnterStage.value = preparing
      else if (elapsed < 5) scriptEnterStage.value = '主持人正在组织开场与第一轮（约 3~10 秒）…'
      else scriptEnterStage.value = '剧情即将就绪，请稍候…'
    }, 120)
  }

  function stopScriptEnterProgress() {
    if (scriptEnterTimer) { clearInterval(scriptEnterTimer); scriptEnterTimer = null }
  }

  async function openScript(id) {
    if (scriptEntering.value) return { needChoice: false }
    scriptError.value = ''
    try {
      const res = await api.getScript(id)
      scriptDetail.value = res.data
      scriptSession.value = res.data?.session || null
      if (res.data?.has_history) {
        scriptPendingId.value = id
        scriptChoiceOpen.value = true
        scriptView.value = 'list'
        mobileView.value = 'content'
        return { needChoice: true }
      }
      await enterScript(id, 'new')
      return { needChoice: false }
    } catch (err) {
      scriptError.value = err.message || '剧本加载失败'
      showNotice(scriptError.value)
      return { needChoice: false }
    }
  }

  async function enterScript(id, mode = 'new') {
    if (scriptEntering.value) return false
    scriptChoiceOpen.value = false
    scriptBusy.value = true
    scriptError.value = ''
    startScriptEnterProgress(mode)
    try {
      const res = await api.enterScript(id, mode)
      const data = res.data || {}
      if (scriptDetail.value?.id !== id) {
        scriptDetail.value = (await api.getScript(id)).data || null
      }
      scriptSession.value = data.session || null
      scriptMessages.value = data.messages || []
      syncScriptRound()
      scriptView.value = 'play'
      activeNav.value = 'discover'
      contentRoute.value = 'discover'
      discoverTab.value = 'script'
      mobileView.value = 'content'
      scriptEnterProgress.value = 100
      scriptEnterStage.value = '载入完成，正在进入…'
      return true
    } catch (err) {
      scriptError.value = err.message || '进入剧本失败'
      showNotice(scriptError.value)
      return false
    } finally {
      stopScriptEnterProgress()
      // 让 100% 短暂停留，避免进度条一闪而过
      if (scriptEnterProgress.value >= 100) {
        await new Promise((resolve) => setTimeout(resolve, 220))
      }
      scriptEntering.value = false
      scriptBusy.value = false
    }
  }

  /**
   * D44：A / B / C 三个交互位统一入口。A、B 点击即以其文案作为本轮用户消息发送；
   * 采用乐观渲染（发言即上屏），失败标「未送达」，成功后用服务端全量消息覆盖。
   */
  async function sendScriptRound(trigger, message) {
    const text = (message || '').trim()
    const id = scriptDetail.value?.id || ''
    const sid = scriptSession.value?.id || ''
    if (!text || scriptBusy.value || !sid || !id) return false
    const normalized = ['option_a', 'option_b'].includes(trigger) ? trigger : 'free'
    scriptBusy.value = true
    scriptError.value = ''
    const pendingIndex = scriptMessages.value.length
    scriptMessages.value = [
      ...scriptMessages.value,
      {
        role: 'user', speaker: '我', avatar: '🙂', content: text, trigger: normalized,
        round_no: 0, stage_no: scriptSession.value?.stage_no || 0,
        created_at: new Date().toISOString(), pending: true, failed: false,
      },
    ]
    scriptOptions.value = [] // 生成中全部禁用
    try {
      const res = await api.scriptRound(id, { session_id: sid, trigger: normalized, message: text })
      const data = res.data || {}
      if (Array.isArray(data.messages)) scriptMessages.value = data.messages
      else if (data.message) scriptMessages.value.push(data.message)
      if (data.session) scriptSession.value = data.session
      syncScriptRound()
      return true
    } catch (err) {
      const item = scriptMessages.value[pendingIndex]
      if (item && item.pending) { item.pending = false; item.failed = true }
      scriptError.value = err.message || '本轮发送失败'
      showNotice(scriptError.value)
      syncScriptRound()
      return false
    } finally {
      scriptBusy.value = false
    }
  }

  /**
   * V1.7.1：括号系统问法走场外提示接口，不推进剧情轮次与阶段状态机。
   * 乐观渲染用户消息 + 系统「正在查看进度」占位，失败标未送达。
   */
  async function sendScriptSystem(text) {
    const msg = (text || '').trim()
    const id = scriptDetail.value?.id || ''
    const sid = scriptSession.value?.id || ''
    if (!msg || scriptBusy.value || !sid || !id) return false
    scriptBusy.value = true
    scriptHintBusy.value = true
    scriptError.value = ''
    const userIndex = scriptMessages.value.length
    scriptMessages.value = [
      ...scriptMessages.value,
      {
        role: 'user', speaker: '我', avatar: '🙂', content: msg, trigger: 'system',
        round_no: scriptSession.value?.round_no || 0,
        stage_no: scriptSession.value?.stage_no || 0,
        created_at: new Date().toISOString(), pending: true, failed: false,
      },
      {
        id: `hint-pending-${Date.now()}`, role: 'system', speaker: '系统', avatar: '🧭',
        content: '正在查看剧情进度…', payload: { type: 'hint' },
        round_no: scriptSession.value?.round_no || 0,
        stage_no: scriptSession.value?.stage_no || 0,
        created_at: new Date().toISOString(), pending: true,
      },
    ]
    try {
      const res = await api.scriptSystem(id, { session_id: sid, message: msg })
      const data = res.data || {}
      if (Array.isArray(data.messages)) scriptMessages.value = data.messages
      if (data.session) scriptSession.value = data.session
      syncScriptRound()
      return true
    } catch (err) {
      const user = scriptMessages.value[userIndex]
      if (user && user.pending) { user.pending = false; user.failed = true }
      scriptMessages.value = scriptMessages.value.slice(0, userIndex + 1)
      scriptError.value = err.message || '系统回复失败'
      showNotice(scriptError.value)
      syncScriptRound()
      return false
    } finally {
      scriptBusy.value = false
      scriptHintBusy.value = false
    }
  }

  async function leaveScript() {
    const id = scriptDetail.value?.id || ''
    const sid = scriptSession.value?.id || ''
    if (id && sid) {
      try { await api.leaveScript(id, sid) } catch { /* 退出不阻断返回 */ }
    }
    scriptView.value = 'list'
    scriptMessages.value = []
    scriptSession.value = null
    scriptOptions.value = []
    scriptEnding.value = null
    mobileView.value = 'list'
    await loadScripts()
  }

  // ---- 自定义创作 ----
  function startCreateScript() {
    scriptEditorMode.value = 'create'
    scriptEditorDraft.value = emptyScriptDefinition()
    scriptEditorDirty.value = false
    scriptView.value = 'editor'
    mobileView.value = 'content'
  }

  async function startEditScript(id) {
    try {
      const res = await api.getScript(id)
      const d = res.data || {}
      if (d.is_builtin) { showNotice('内置剧本不可编辑，可导出后新建副本'); return false }
      scriptEditorMode.value = 'edit'
      scriptEditorDraft.value = {
        title: d.title, genre: d.genre, cover: d.cover, summary: d.summary,
        author: d.author, difficulty: d.difficulty, player_role: d.player_role,
        opening: d.opening, gm_prompt: d.gm_prompt,
        roles: JSON.parse(JSON.stringify(d.roles || [])),
        stages: JSON.parse(JSON.stringify(d.stages || [])),
        clues: JSON.parse(JSON.stringify(d.clues || [])),
        endings: JSON.parse(JSON.stringify(d.endings || [])),
        sort: d.sort || 0,
      }
      scriptDetail.value = d
      scriptEditorDirty.value = false
      scriptView.value = 'editor'
      mobileView.value = 'content'
      return true
    } catch (err) {
      showNotice(err.message || '剧本读取失败')
      return false
    }
  }

  async function saveScriptDraft(definition) {
    const body = JSON.parse(JSON.stringify(definition || scriptEditorDraft.value || {}))
    delete body.id; delete body.is_builtin; delete body.created_at; delete body.updated_at
    delete body.has_history; delete body.session
    try {
      const res = scriptEditorMode.value === 'edit' && scriptDetail.value?.id
        ? await api.updateScript(scriptDetail.value.id, body)
        : await api.createScript(body)
      scriptDetail.value = res.data || null
      scriptEditorDraft.value = body
      scriptEditorDirty.value = false
      showNotice('剧本已保存')
      await loadScripts()
      return res.data || null
    } catch (err) {
      showNotice(err.message || '保存失败，请检查必填项与引用完整性')
      return null
    }
  }

  async function playScriptDraft() {
    const saved = await saveScriptDraft()
    if (!saved?.id) return false
    scriptEditorDirty.value = false
    return enterScript(saved.id, 'new')
  }

  // ---- 导入 / 导出 / 删除 ----
  async function exportScripts(ids = []) {
    try {
      const res = await api.exportScripts(ids)
      return res.data || null
    } catch (err) {
      showNotice(err.message || '导出失败')
      return null
    }
  }

  async function importScriptItems(payload) {
    try {
      const res = await api.importScripts(payload)
      const d = res.data || {}
      showNotice(`导入完成：新建 ${(d.created || []).length} 个${(d.overwritten || []).length ? `，覆盖 ${d.overwritten.length} 个` : ''}`)
      await loadScripts()
      return d
    } catch (err) {
      showNotice(err.message || '导入失败')
      return null
    }
  }

  async function deleteScriptById(id) {
    try {
      const item = scripts.value.find((s) => s.id === id)
      await api.deleteScript(id)
      showNotice(`已删除「${item?.title || '剧本'}」`)
      await loadScripts()
      return true
    } catch (err) {
      showNotice(err.message || '删除失败')
      return false
    }
  }

  /** 离开发现页 / 切换项目时清理剧本杀状态。 */
  function resetScript() {
    scriptView.value = 'list'
    scriptChoiceOpen.value = false
    scriptImportOpen.value = false
    scriptManagerOpen.value = false
    scriptImportItems.value = []
    scriptEditorDraft.value = null
    scriptEditorDirty.value = false
    scriptBusy.value = false
    scriptHintBusy.value = false
    stopScriptEnterProgress()
    scriptEntering.value = false
    scriptEnterProgress.value = 0
    scriptEnterStage.value = ''
    scriptMessages.value = []
    scriptSession.value = null
    scriptDetail.value = null
    scriptOptions.value = []
    scriptEnding.value = null
    scriptError.value = ''
  }

  // ------------------------------------------------------------ 发送（V1.0 逻辑保留）
  async function send(text) {
    const content = (text || '').trim()
    if (!content || busy.value || !sessionId.value) return
    clearError()

    messages.value.push({
      id: `u-${Date.now()}`, role: 'user', content,
      createdAt: new Date().toISOString(), pending: false,
    })
    // V1.2 修复（T1.35）：必须用 reactive 包装后再 push。普通对象 push 进 ref 数组后，
    // 数组里读到的是 Vue 代理，后续对原始对象的修改不会触发依赖更新，rendered computed
    // 一直返回缓存 → 界面永久卡在「正在输入」，即使后端已把回复落库。
    const assistant = reactive({
      id: `a-${Date.now()}`, role: 'assistant', content: '',
      createdAt: new Date().toISOString(), pending: true,
    })
    messages.value.push(assistant)

    busy.value = true
    streaming.value = true
    controller = new AbortController()
    let streamDone = false

    try {
      await api.chatStream(
        { session_id: sessionId.value, message: content },
        {
          onStatus: (data) => { querying.value = data?.phase === 'querying' },
          onToken: (token) => { assistant.content += token; assistant.pending = false },
          onDone: (data) => {
            streamDone = true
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
      querying.value = false
      controller = null
      // V1.2 修复（T1.35）：流式完成后以数据库为准回填一次，清除临时气泡，
      // 保证聊天面板与会话列表一致；仅确认收到 done（后端已落库）时执行，
      // 错误路径仍保留本地错误提示，避免冲掉用户刚发的消息。
      if (streamDone) {
        try { await loadHistory() } catch { /* 保留已渲染的回复 */ }
      }
      await Promise.all([refreshStatus(), loadSessions()])
    }
  }

  // 兜底：生成结束后若仍残留 pending 占位（如 SSE 断流 / 未知异常），
  // 自动与数据库对账，避免「正在输入」永久卡住。
  watch([busy, () => messages.value.some((m) => m.pending)], ([isBusy, hasPending]) => {
    if (!isBusy && hasPending) loadHistory().catch(() => {})
  })

  function stop() { if (controller) controller.abort() }

  async function init() {
    await Promise.all([
      refreshStatus(), loadPersonas(), loadProfiles(), loadPresets(),
      loadSessions(), loadSettings('global'), loadUserProfile(), loadModels(),
    ])
    if (sessionId.value && isHidden(sessionId.value)) {
      // T1.39：localStorage 里仍指向被隐藏会话时，不打开窗口，保持空态
      setSession('')
      contentRoute.value = 'empty'
    } else if (sessionId.value) {
      try {
        await loadHistory()
        contentRoute.value = 'chat'
        await loadSettings('session')
      } catch {
        // 会话已失效（如清库）：静默新建，保证刷新后永远可用
        await newSession()
      }
    } else if (hiddenSessionIds.value.length) {
      // T1.39：存在被隐藏的会话时不自动重建默认会话，否则会把隐藏态冲掉
      contentRoute.value = 'empty'
    } else {
      await newSession()
    }
  }

  return {
    // V1.0
    sessionId, messages, busy, streaming, status, version, model, ollama,
    turnCount, personas, personaId, systemPrompt, error, notice, voiceEnabled,
    canSend, init, refreshStatus, loadPersonas, loadHistory, newSession,
    send, stop, showNotice, clearError,
    // V1.1
    profiles, presets, sessions, nearby, settingsData, activeNav, contentRoute,
    selectedProfileId, currentProfile, mobileView, unread, searchQuery,
    defaultProfile, selectedProfile, activeSession,
    registerLeaveGuard, clearLeaveGuard, canLeave,
    loadProfiles, loadPresets, loadSessions, loadSettings, loadNearby,
    switchNav, openChat, selectSession, openProfile, openAdd, openNearby,
    openSettings, backToList,
    addProfile, saveProfile, removeProfile, addFromPreset, saveSettings,
    createPreset, removePreset, restorePresets,
    // V1.2
    userProfile, loadUserProfile, saveUserProfile,
    // V1.2 补丁 T1.39
    hiddenSessionIds, isHidden, hideCurrentSession, unhideSession,
    // V1.2 补丁 T1.40
    discoverTab, openDiscover, selectDiscoverTab,
    // V1.4 发现 · 直播
    liveRooms, liveRoom, liveSessionId, liveMessages, liveBusy, liveView,
    liveWindowSeconds, liveCountdown, liveHasHistory, liveChoiceOpen,
    liveSettingsOpen, liveBatchId, liveError,
    loadLiveRooms, refreshLiveRooms, openLiveRoom, enterLiveRoom, sendLiveRound, autoLiveRound,
    leaveLiveRoom, openLiveRoomSettings, closeLiveRoomSettings,
    loadLiveRoomSettings, saveLiveRoomSettings, resetLive, stopLiveTimer, startLiveTimer,
    // V1.4.2 直播间管理
    liveSettingsMode, liveAllRooms, liveManagerOpen, liveImportOpen, liveImportItems,
    liveImportFileName, startCreateLiveRoom, createLiveRoom, loadAllLiveRooms,
    exportLiveRooms, importLiveRooms, deleteLiveRoom,
    // 动态模型选择
    modelList, modelDefault, ollamaReachable, switchingModel, loadModels, switchModel,
    // V1.6 伴侣能力
    toolsData, querying, toolsBusy, loadTools, toggleTool, saveNetwork,
    removeMemory, removeReminder,
    // V1.7 发现 · 剧本杀
    scriptConfig, scripts, scriptDetail, scriptSession, scriptMessages, scriptBusy,
    scriptView, scriptEditorMode, scriptEditorDraft, scriptEditorDirty,
    scriptImportOpen, scriptImportItems, scriptImportFileName, scriptManagerOpen,
    scriptChoiceOpen, scriptPendingId, scriptError, scriptOptions, scriptEnding,
    scriptEntering, scriptEnterProgress, scriptEnterStage,
    scriptHintBusy, scriptSystem,
    loadScriptConfig, loadScripts, openScript, enterScript, sendScriptRound, leaveScript,
    sendScriptSystem,
    startCreateScript, startEditScript, saveScriptDraft, playScriptDraft,
    exportScripts, importScriptItems, deleteScriptById, resetScript,
  }
})
