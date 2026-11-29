<script setup>
import { onMounted, ref, watch } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'

/** 右侧内容区 · 设置：两层对话参数 + 性格预设管理 + 服务状态。 */
const store = useAppStore()
const scope = ref('global')
const fields = ref({
  temperature: '', top_p: '', max_tokens: '',
  context_rounds: '', max_chars: '', stream_enabled: true,
})
const saving = ref(false)
const newPreset = ref({ name: '', description: '', system_prompt: '' })
const showPresetForm = ref(false)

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

watch(() => store.settingsData, fill, { deep: true })
onMounted(async () => { await store.loadSettings('global'); fill() })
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
      <!-- 服务状态 -->
      <section class="detail-section">
        <h4>服务状态</h4>
        <div class="readonly-grid">
          <div><span>产品版本</span><b>v{{ store.version || '1.1.0' }}</b></div>
          <div><span>推理模型</span><b>{{ store.model || '—' }}</b></div>
          <div><span>Ollama</span><b>{{ store.ollama === 'ready' ? '模型就绪' : store.ollama }}</b></div>
          <div><span>任务锁</span><b>{{ store.status }}</b></div>
        </div>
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
          本版本（V1.1）只做界面重构与多伴侣档案体系：不实现「梦境」自动生成、生图（V2.0）、语音合成（V3.0）、账号与云同步。
          全部数据保存在本机 SQLite，不上传云端。
        </p>
      </section>
    </div>
  </div>
</template>
