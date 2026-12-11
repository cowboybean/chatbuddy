<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'
import Avatar from './Avatar.vue'
import { AVATARS, GENDERS, calcAge, todayStr } from '../shared'

/**
 * 右侧内容区 · 设置：V1.2 顶部「用户基本信息」区（D10）+ 两层对话参数 + 性格预设管理 + 服务状态。
 * 左上角用户头像点击进入此页。
 */
const store = useAppStore()
const scope = ref('global')
const fields = ref({
  temperature: '', top_p: '', max_tokens: '',
  context_rounds: '', max_chars: '', stream_enabled: true,
})
const saving = ref(false)
const selectedModel = ref('')
function formatSize(bytes) {
  const n = Number(bytes) || 0
  if (!n) return '—'
  return n >= 1024 ** 3 ? `${(n / 1024 ** 3).toFixed(2)} GB` : `${Math.round(n / 1024 ** 2)} MB`
}
async function applyModel() {
  if (!selectedModel.value || selectedModel.value === store.model) return
  try {
    await store.switchModel(selectedModel.value)
  } catch (err) {
    store.showNotice(err.message || '切换失败')
  }
}
const newPreset = ref({ name: '', description: '', system_prompt: '' })
const showPresetForm = ref(false)

// ------------------------------------------------------------ V1.2 用户基本信息
const GENDER_OPTIONS_USER = GENDERS
const blankUser = () => ({
  name: '我', nickname: '', gender: '保密', avatar: '🙂', birthday: '', signature: '',
})
const userForm = ref(blankUser())
const userOriginal = ref(JSON.stringify(blankUser()))
const userSaving = ref(false)
const userDirty = computed(() => JSON.stringify(userForm.value) !== userOriginal.value)
const userAge = computed(() => calcAge(userForm.value.birthday))
const maxBirthday = todayStr()

function fillUser() {
  const u = store.userProfile || {}
  userForm.value = {
    name: u.name || '我', nickname: u.nickname || '', gender: u.gender || '保密',
    avatar: u.avatar || '🙂', birthday: u.birthday || '', signature: u.signature || '',
  }
  userOriginal.value = JSON.stringify(userForm.value)
}

async function saveUser() {
  const name = (userForm.value.name || '').trim()
  if (!name) { store.showNotice('名称不能为空'); return }
  userSaving.value = true
  try {
    await store.saveUserProfile({ ...userForm.value, name })
    fillUser()
    store.showNotice('用户基本信息已保存')
  } catch (err) {
    store.showNotice(err.message || '保存失败')
  } finally {
    userSaving.value = false
  }
}

function revertUser() {
  userForm.value = JSON.parse(userOriginal.value)
  store.showNotice('已撤销未保存的修改')
}

function fill() {
  const effective = store.settingsData?.effective || {}
  fields.value = {
    temperature: effective.temperature ?? '',
    top_p: effective.top_p ?? '',
    max_tokens: effective.max_tokens ?? '',
    context_rounds: effective.context_rounds ?? '',
    max_chars: effective.max_chars ?? '',
    stream_enabled: effective.stream_enabled ?? true,
  }
}

async function switchScope(value) {
  scope.value = value
  await store.loadSettings(value)
}

async function save() {
  saving.value = true
  try {
    const payload = { stream_enabled: fields.value.stream_enabled }
    for (const key of ['temperature', 'top_p']) {
      if (fields.value[key] !== '' && fields.value[key] !== null) payload[key] = Number(fields.value[key])
    }
    for (const key of ['max_tokens', 'context_rounds', 'max_chars']) {
      if (fields.value[key] !== '' && fields.value[key] !== null) payload[key] = Number(fields.value[key])
    }
    await store.saveSettings(payload, scope.value)
    await store.loadSettings(scope.value)
  } catch (err) {
    store.showNotice(err.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function clearOverride() {
  try {
    await store.saveSettings({
      temperature: null, top_p: null, max_tokens: null,
      context_rounds: null, max_chars: null, stream_enabled: true,
    }, 'session')
    await store.loadSettings('session')
    store.showNotice('已清除会话覆盖，恢复全局默认')
  } catch (err) {
    store.showNotice(err.message || '清除失败')
  }
}

async function addPreset() {
  const name = (newPreset.value.name || '').trim()
  const prompt = (newPreset.value.system_prompt || '').trim()
  if (!name || !prompt) { store.showNotice('预设名称与提示词不能为空'); return }
  try {
    await store.createPreset({ ...newPreset.value, name, system_prompt: prompt })
    newPreset.value = { name: '', description: '', system_prompt: '' }
    showPresetForm.value = false
  } catch (err) {
    store.showNotice(err.message || '新增失败')
  }
}

async function removePreset(id) {
  try { await store.removePreset(id) } catch (err) { store.showNotice(err.message || '删除失败') }
}

async function restore() {
  if (!window.confirm('恢复默认会删除所有自定义性格预设，确定继续吗？')) return
  try { await store.restorePresets() } catch (err) { store.showNotice(err.message || '恢复失败') }
}

function goChat() { store.openChat() }

// ------------------------------------------------------------ V1.6 伴侣能力
const networkKey = ref('')
const groupedTools = computed(() => {
  const tools = store.toolsData?.tools || []
  return {
    p0: tools.filter((t) => t.group === 'p0'),
    p1: tools.filter((t) => t.group === 'p1'),
    network: tools.filter((t) => t.group === 'network'),
  }
})

async function refreshTools() {
  try { await store.loadTools() } catch (err) { store.showNotice(err.message || '能力清单加载失败') }
}

async function toggleTool(tool) {
  try { await store.toggleTool(tool.name, !tool.enabled) }
  catch (err) { store.showNotice(err.message || '切换失败') }
}

async function applyNetwork() {
  const enabled = !store.toolsData?.network?.enabled
  if (enabled && !window.confirm('启用联网能力后，伴侣可能访问外部服务，不再满足「零联网 / 数据不出本机」。确认启用吗？')) return
  const payload = { enabled }
  if (networkKey.value.trim()) payload.api_key = networkKey.value.trim()
  try {
    await store.saveNetwork(payload)
    networkKey.value = ''
  } catch (err) { store.showNotice(err.message || '保存失败') }
}

async function saveNetworkKey() {
  if (!networkKey.value.trim()) { store.showNotice('请先填写 API Key'); return }
  try {
    await store.saveNetwork({ api_key: networkKey.value.trim() })
    networkKey.value = ''
  } catch (err) { store.showNotice(err.message || '保存失败') }
}

async function delMemory(id) {
  try { await store.removeMemory(id) } catch (err) { store.showNotice(err.message || '删除失败') }
}

async function delReminder(id) {
  try { await store.removeReminder(id) } catch (err) { store.showNotice(err.message || '删除失败') }
}

// 用户档案在别处（如左上角头像）更新时同步回填
watch(() => store.userProfile, fillUser, { deep: true })
watch(() => store.settingsData, fill, { deep: true })
watch(() => store.model, (v) => { if (!selectedModel.value && v) selectedModel.value = v })
onMounted(async () => {
  await Promise.all([store.loadSettings('global'), store.loadModels(), refreshTools()])
  fill()
  fillUser()
  selectedModel.value = store.model || ''
})
</script>

<template>
  <div class="wx-form-panel">
    <header class="wx-panel-head">
      <button class="wx-back" title="返回聊天" @click="goChat"><Icon name="back" :size="20" /></button>
      <h2>设置</h2>
      <div class="head-spacer"></div>
      <button class="head-text-btn" title="关闭" @click="goChat"><Icon name="close" :size="18" /></button>
    </header>

    <div class="wx-form-scroll settings-scroll">
      <!-- V1.2：用户基本信息 -->
      <section class="detail-section">
        <h4>用户基本信息 <small>仅保存在本机；昵称会被伴侣写进对话设定</small></h4>
        <div class="user-hero">
          <Avatar :text="userForm.avatar" :size="56" round />
          <div class="hero-text">
            <h3>{{ userForm.nickname || userForm.name }}</h3>
            <p>{{ userForm.signature || '还没有个性签名' }}</p>
            <div class="hero-tags">
              <span class="tag-soft">{{ userForm.gender }}</span>
              <span v-if="userAge !== null" class="tag-soft">{{ userAge }} 岁</span>
              <span v-if="userDirty" class="tag-soft dirty">未保存</span>
            </div>
          </div>
        </div>

        <div class="form-grid">
          <label class="form-field">
            <span>名称 <b>*</b></span>
            <input v-model="userForm.name" type="text" maxlength="30" placeholder="例如：阿牛" />
          </label>
          <label class="form-field">
            <span>昵称 <small>伴侣对你的称呼，写入对话设定</small></span>
            <input v-model="userForm.nickname" type="text" maxlength="30" placeholder="在 TA 这里的昵称" />
          </label>
          <label class="form-field">
            <span>性别</span>
            <select v-model="userForm.gender">
              <option v-for="g in GENDER_OPTIONS_USER" :key="g" :value="g">{{ g }}</option>
            </select>
          </label>
          <label class="form-field">
            <span>生日 <small>出生年月日</small></span>
            <div class="birthday-row">
              <input v-model="userForm.birthday" type="date" :max="maxBirthday" />
              <span class="age-badge" :class="{ empty: userAge === null }">{{ userAge === null ? '年龄未知' : `${userAge} 岁` }}</span>
            </div>
          </label>
          <label class="form-field wide">
            <span>个性签名</span>
            <input v-model="userForm.signature" type="text" maxlength="100" placeholder="一句话介绍自己" />
          </label>
        </div>

        <div class="user-avatar-block">
          <span class="field-label">头像</span>
          <div class="avatar-picker">
            <button
              v-for="item in AVATARS" :key="item"
              :class="{ active: userForm.avatar === item }"
              @click="userForm.avatar = item"
            >{{ item }}</button>
          </div>
        </div>

        <div class="settings-actions">
          <button class="btn-ghost" :disabled="!userDirty" @click="revertUser">撤销</button>
          <div class="foot-spacer"></div>
          <button class="btn-primary" :disabled="userSaving || !userDirty" @click="saveUser">
            {{ userSaving ? '保存中…' : '保存用户信息' }}
          </button>
        </div>
      </section>

      <!-- 服务状态 -->
      <section class="detail-section">
        <h4>服务状态</h4>
        <div class="readonly-grid">
          <div><span>产品版本</span><b>v{{ store.version || '1.2.0' }}</b></div>
          <div><span>推理模型</span><b>{{ store.model || '—' }}</b></div>
          <div><span>Ollama</span><b>{{ store.ollama === 'ready' ? '模型就绪' : store.ollama }}</b></div>
          <div><span>任务锁</span><b>{{ store.status }}</b></div>
        </div>
      </section>

      <!-- V1.6 伴侣能力（T1.69 / T1.70 / D40 / D41） -->
      <section class="detail-section">
        <h4>伴侣能力 <small>工具调用与本地记忆；默认全本地、零联网</small></h4>
        <div class="readonly-grid">
          <div><span>工具总开关</span><b>{{ store.toolsData?.tools_enabled ? '开启' : '关闭' }}</b></div>
          <div><span>已启用能力</span><b>{{ (store.toolsData?.tools || []).filter((t) => t.enabled).length }} 项</b></div>
          <div><span>长期记忆</span><b>{{ (store.toolsData?.memories || []).length }} 条</b></div>
          <div><span>本地提醒</span><b>{{ (store.toolsData?.reminders || []).length }} 条</b></div>
        </div>
        <p class="field-hint">时间与档案等事实每轮由系统直接告知伴侣，工具只承担按需查询；能力关闭或调用失败时自动降级为普通聊天。</p>

        <h5 class="tool-subhead">基础能力 · 本地</h5>
        <div class="preset-manage">
          <div v-for="tool in groupedTools.p0" :key="tool.name" class="preset-row">
            <span class="preset-icon"><Icon name="sparkle" :size="16" /></span>
            <div class="preset-text"><b>{{ tool.label }}</b><small>{{ tool.description }}（参数：{{ tool.parameters }}）</small></div>
            <label class="switch">
              <input type="checkbox" :checked="tool.enabled" :disabled="store.toolsBusy" @change="toggleTool(tool)" />
              <i></i><b>{{ tool.enabled ? '开' : '关' }}</b>
            </label>
          </div>
        </div>

        <h5 class="tool-subhead">记忆与提醒 · 本地</h5>
        <div class="preset-manage">
          <div v-for="tool in groupedTools.p1" :key="tool.name" class="preset-row">
            <span class="preset-icon"><Icon name="sparkle" :size="16" /></span>
            <div class="preset-text"><b>{{ tool.label }}</b><small>{{ tool.description }}</small></div>
            <label class="switch">
              <input type="checkbox" :checked="tool.enabled" :disabled="store.toolsBusy" @change="toggleTool(tool)" />
              <i></i><b>{{ tool.enabled ? '开' : '关' }}</b>
            </label>
          </div>
        </div>

        <h5 class="tool-subhead">联网能力 · 默认关闭</h5>
        <p class="field-hint risk-note">⚠ 启用后不再满足「零联网 / 数据不出本机」：联网能力会按你的显式授权访问外部服务，对话与档案本体仍只存本机。本版仅提供开关占位，不会发起真实网络请求。</p>
        <div class="preset-manage">
          <div v-for="tool in groupedTools.network" :key="tool.name" class="preset-row">
            <span class="preset-icon"><Icon name="info" :size="16" /></span>
            <div class="preset-text"><b>{{ tool.label }}</b><small>{{ tool.description }}（需联网）</small></div>
            <label class="switch">
              <input type="checkbox" :checked="tool.enabled" :disabled="store.toolsBusy || !store.toolsData?.network?.enabled" @change="toggleTool(tool)" />
              <i></i><b>{{ tool.enabled ? '开' : '关' }}</b>
            </label>
          </div>
        </div>
        <div class="form-grid">
          <label class="form-field wide switch-field">
            <span>联网总闸 <small>API Key 由你自填，只存本机服务端、不回显明文</small></span>
            <label class="switch">
              <input type="checkbox" :checked="!!store.toolsData?.network?.enabled"
                     :disabled="store.toolsBusy" @change="applyNetwork" />
              <i></i><b>{{ store.toolsData?.network?.enabled ? '已启用' : '已关闭' }}</b>
            </label>
          </label>
          <label class="form-field wide">
            <span>API Key <small>{{ store.toolsData?.network?.api_key_set ? '已配置（不回显）' : '未配置' }}</small></span>
            <input v-model="networkKey" type="password" maxlength="500" placeholder="留空不修改；仅在你启用联网能力时需要" />
          </label>
        </div>
        <div class="settings-actions">
          <div class="foot-spacer"></div>
          <button class="btn-primary" :disabled="store.toolsBusy || !networkKey.trim()" @click="saveNetworkKey">保存 API Key</button>
        </div>

        <h5 class="tool-subhead">长期记忆 <small>{{ (store.toolsData?.memories || []).length }} 条</small></h5>
        <div class="preset-manage">
          <div v-for="m in store.toolsData?.memories || []" :key="m.id" class="preset-row">
            <div class="preset-text"><b>{{ m.key }}</b><small>{{ m.content }} · {{ m.source }} · 命中 {{ m.hit_count }} 次</small></div>
            <button class="icon-btn danger" title="删除这条记忆" @click="delMemory(m.id)"><Icon name="trash" :size="15" /></button>
          </div>
          <p v-if="!(store.toolsData?.memories || []).length" class="field-hint">还没有长期记忆，伴侣记住的偏好与约定会出现在这里。</p>
        </div>

        <h5 class="tool-subhead">本地提醒 <small>{{ (store.toolsData?.reminders || []).length }} 条</small></h5>
        <div class="preset-manage">
          <div v-for="r in store.toolsData?.reminders || []" :key="r.id" class="preset-row">
            <div class="preset-text"><b>{{ r.due_at }}</b><small>{{ r.content }} · {{ r.status }}</small></div>
            <button class="icon-btn danger" title="删除这条提醒" @click="delReminder(r.id)"><Icon name="trash" :size="15" /></button>
          </div>
          <p v-if="!(store.toolsData?.reminders || []).length" class="field-hint">还没有提醒。</p>
        </div>
      </section>

      <!-- 动态模型选择（2026-11-30） -->
      <section class="detail-section">
        <h4>推理模型 <small>从 Ollama 已导入模型中选择，即时生效、无需重启</small></h4>
        <div class="readonly-grid">
          <div><span>当前生效</span><b>{{ store.model || '—' }}</b></div>
          <div><span>配置默认</span><b>{{ store.modelDefault || '—' }}</b></div>
          <div><span>Ollama</span><b>{{ store.ollamaReachable ? '已连接' : '未连接' }}</b></div>
          <div><span>可用模型</span><b>{{ store.modelList.length }} 个</b></div>
        </div>
        <div class="form-grid" style="margin-top: 14px">
          <label class="form-field wide">
            <span>选择模型 <small>切换会卸载旧模型以释放显存；首次加载大模型可能需 1~2 分钟</small></span>
            <select v-model="selectedModel" :disabled="store.switchingModel || !store.ollamaReachable">
              <option value="" disabled>请选择模型</option>
              <option v-for="m in store.modelList" :key="m.name" :value="m.name">
                {{ m.name }}（{{ m.parameter_size || '未知规模' }} / {{ formatSize(m.size) }}）
              </option>
            </select>
          </label>
        </div>
        <div class="settings-actions">
          <button class="btn-ghost" :disabled="store.switchingModel || !store.modelDefault"
                  @click="selectedModel = store.modelDefault">选中默认模型</button>
          <div class="foot-spacer"></div>
          <button class="btn-primary"
                  :disabled="store.switchingModel || !selectedModel || selectedModel === store.model"
                  @click="applyModel">
            {{ store.switchingModel ? '切换中…' : '应用模型' }}
          </button>
        </div>
        <p class="field-hint">列表来自 Ollama /api/tags，新导入的模型会自动出现；选择会保存在本机，重启后端后仍生效。8GB 显存无法同时常驻两个大模型，切换时自动卸载旧模型。切换不会改动 .env，可随时选回原模型。</p>
      </section>

      <!-- 两层配置 -->
      <section class="detail-section">
        <h4>对话参数 <small>全局默认 / 会话覆盖两层生效</small></h4>
        <div class="scope-tabs">
          <button :class="{ active: scope === 'global' }" @click="switchScope('global')">全局默认</button>
          <button :class="{ active: scope === 'session' }" :disabled="!store.sessionId" @click="switchScope('session')">
            当前会话覆盖
          </button>
        </div>
        <p class="field-hint">
          {{ scope === 'global'
            ? '留空的数值项不会传给 Ollama，沿用后端内置默认；新建会话自动套用这里的配置。'
            : '会话级配置优先于全局默认；未填的项沿用全局默认。' }}
        </p>
        <div class="form-grid">
          <label class="form-field">
            <span>temperature</span>
            <input v-model="fields.temperature" type="number" step="0.05" min="0" max="2" placeholder="留空 = 默认" />
          </label>
          <label class="form-field">
            <span>top_p</span>
            <input v-model="fields.top_p" type="number" step="0.05" min="0" max="1" placeholder="留空 = 默认" />
          </label>
          <label class="form-field">
            <span>max_tokens</span>
            <input v-model="fields.max_tokens" type="number" step="1" min="1" placeholder="留空 = 默认" />
          </label>
          <label class="form-field">
            <span>上下文轮数</span>
            <input v-model="fields.context_rounds" type="number" step="1" min="1" placeholder="20" />
          </label>
          <label class="form-field">
            <span>上下文最大字符</span>
            <input v-model="fields.max_chars" type="number" step="1" min="1" placeholder="12000" />
          </label>
          <label class="form-field wide switch-field">
            <span>SSE 流式输出</span>
            <label class="switch">
              <input v-model="fields.stream_enabled" type="checkbox" />
              <i></i><b>{{ fields.stream_enabled ? '开启（主路径）' : '关闭标识' }}</b>
            </label>
          </label>
        </div>
        <div class="settings-actions">
          <button v-if="scope === 'session'" class="btn-ghost" @click="clearOverride">清除会话覆盖</button>
          <div class="foot-spacer"></div>
          <button class="btn-primary" :disabled="saving" @click="save">{{ saving ? '保存中…' : '保存配置' }}</button>
        </div>
        <p class="field-hint">注：流式主路径 / 非流式兜底、4K 裁剪算法与全局锁语义为 V1.0 既定决策，此处不作改变。</p>
      </section>

      <!-- 性格预设 -->
      <section class="detail-section">
        <h4>性格 / 人设预设 <small>由 persona_presets 表驱动</small></h4>
        <div class="preset-manage">
          <div v-for="preset in store.presets" :key="preset.id" class="preset-row">
            <span class="preset-icon"><Icon name="sparkle" :size="16" /></span>
            <div class="preset-text">
              <b>{{ preset.name }}</b>
              <small>{{ preset.description || '自定义预设' }}</small>
            </div>
            <span v-if="preset.is_builtin" class="tag-default">内置</span>
            <button
              v-else class="icon-btn danger" title="删除自定义预设" @click="removePreset(preset.id)"
            ><Icon name="trash" :size="15" /></button>
          </div>
        </div>

        <button class="btn-ghost wide-btn" @click="showPresetForm = !showPresetForm">
          <Icon name="plus" :size="15" /> 新增自定义性格
        </button>
        <div v-if="showPresetForm" class="preset-form">
          <input v-model="newPreset.name" type="text" maxlength="30" placeholder="预设名称" />
          <input v-model="newPreset.description" type="text" maxlength="120" placeholder="一句话描述" />
          <textarea v-model="newPreset.system_prompt" rows="4" maxlength="2000" placeholder="system_prompt 内容"></textarea>
          <div class="settings-actions">
            <div class="foot-spacer"></div>
            <button class="btn-ghost" @click="showPresetForm = false">取消</button>
            <button class="btn-primary" @click="addPreset">保存预设</button>
          </div>
        </div>
        <button class="btn-ghost wide-btn" @click="restore"><Icon name="refresh" :size="15" /> 恢复默认预设</button>
      </section>

      <section class="detail-section">
        <h4>范围说明</h4>
        <p class="field-hint">
          本版本（V1.2）新增用户档案（名称 / 昵称 / 性别 / 头像 / 生日 / 个性签名）、伴侣生日与自动年龄、会话与伴侣一对一；
          不实现「梦境」自动生成、生图（V2.0）、语音合成（V3.0）、账号与云同步。全部数据保存在本机 SQLite，不上传云端。
        </p>
      </section>
    </div>
  </div>
</template>

<style scoped>
.tool-subhead {
  margin: 18px 0 8px;
  font-size: 13px;
  font-weight: 600;
  color: #4a4a4a;
}
.tool-subhead small { font-weight: 400; color: #8a8a8a; margin-left: 6px; }
.risk-note {
  color: #c0392b;
  background: #fff3f0;
  border-radius: 6px;
  padding: 9px 11px;
  line-height: 1.6;
}
</style>
