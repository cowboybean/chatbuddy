<script setup>
import { computed, onMounted, ref } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'

/**
 * V1.4.1：直播间设置独立页面。
 * 覆盖基础信息、主题与内容梗概、观众与弹幕偏好、保留字段（第 5 项）四块。
 * 保存走 PUT /live/rooms/{id}/settings 部分更新，下一轮直播生效。
 * V1.4.2：同一页面承担「新建直播间」——mode=create 时保存走 POST /live/rooms。
 */
const store = useAppStore()
const room = computed(() => store.liveRoom || {})
const isCreate = computed(() => store.liveSettingsMode === 'create')
const saving = ref(false)
const loading = ref(true)
const error = ref('')
const snapshot = ref('')
const form = ref(isCreate.value ? emptyForm(true) : emptyForm())

function emptyForm(withDefaults = false) {
  return {
    name: '',
    title: '',
    avatar: '🎙️',
    host_name: '',
    topic: '',
    synopsis: '',
    viewers_base: withDefaults ? 128 : 0,
    likes_base: withDefaults ? 2048 : 0,
    show_danmaku: true,
    reserved_fields: [],
  }
}

function normalize(src = {}) {
  return {
    name: src.name || '',
    title: src.title || '',
    avatar: src.avatar || '🎙️',
    host_name: src.host_name || '',
    topic: src.topic || '',
    synopsis: src.synopsis || '',
    viewers_base: Number(src.viewers_base) || 0,
    likes_base: Number(src.likes_base) || 0,
    show_danmaku: src.show_danmaku !== false && src.show_danmaku !== 0,
    reserved_fields: (src.reserved_fields || []).map((f) => ({
      key: f.key || '',
      label: f.label || '',
      value: f.value || '',
    })),
  }
}

onMounted(async () => {
  if (isCreate.value) {
    snapshot.value = JSON.stringify(form.value)
    loading.value = false
    return
  }
  const data = await store.loadLiveRoomSettings(room.value.id)
  form.value = normalize(data || room.value)
  snapshot.value = JSON.stringify(form.value)
  loading.value = false
})

const dirty = computed(() => JSON.stringify(form.value) !== snapshot.value)

function addReserved() {
  if (form.value.reserved_fields.length >= 12) return
  form.value.reserved_fields.push({ key: '', label: '', value: '' })
}
function removeReserved(index) {
  form.value.reserved_fields.splice(index, 1)
}
function back() {
  const tip = isCreate.value
    ? '新建的直播间还没保存，确定放弃吗？'
    : '直播间设置还有未保存的修改，确定离开吗？'
  if (dirty.value && !window.confirm(tip)) return
  store.closeLiveRoomSettings()
}

async function save() {
  error.value = ''
  const f = form.value
  if (!f.name.trim()) { error.value = '直播间名称不能为空'; return }
  if (!f.host_name.trim()) { error.value = '主播名不能为空'; return }
  if (!f.avatar.trim()) { error.value = '头像不能为空'; return }
  const viewers = Number(f.viewers_base)
  const likes = Number(f.likes_base)
  if (!Number.isFinite(viewers) || viewers < 0) { error.value = '观众数必须是非负整数'; return }
  if (!Number.isFinite(likes) || likes < 0) { error.value = '点赞数必须是非负整数'; return }

  const payload = {
    name: f.name.trim(),
    title: f.title.trim(),
    avatar: f.avatar.trim(),
    host_name: f.host_name.trim(),
    topic: f.topic.trim(),
    synopsis: f.synopsis.trim(),
    viewers_base: Math.round(viewers),
    likes_base: Math.round(likes),
    show_danmaku: Boolean(f.show_danmaku),
    reserved_fields: f.reserved_fields
      .map((item) => ({
        key: (item.key || item.label || '').trim(),
        label: (item.label || item.key || '').trim(),
        value: (item.value || '').trim(),
      }))
      .filter((item) => item.label || item.value),
  }
  saving.value = true
  const ok = await store.saveLiveRoomSettings(payload)
  saving.value = false
  if (ok) {
    form.value = normalize(payload)
    snapshot.value = JSON.stringify(form.value)
    store.closeLiveRoomSettings()
  }
}
</script>

<template>
  <div class="live-settings-page">
    <div class="live-settings-head">
      <button class="live-back" :title="isCreate ? '返回列表' : '返回直播间'" @click="back">
        <Icon name="back" :size="20" />
      </button>
      <div class="live-settings-title">
        <h2>{{ isCreate ? '新建直播间' : '直播间设置' }}</h2>
        <p v-if="isCreate">填好基础信息和内容，创建后直接开场</p>
        <p v-else>{{ room.name || '当前直播间' }} · 修改后下一轮生效</p>
      </div>
      <button class="live-settings-save" :disabled="saving || loading" @click="save">
        {{ saving ? (isCreate ? '创建中…' : '保存中…') : (isCreate ? '创建' : '保存') }}
      </button>
    </div>

    <div v-if="loading" class="live-settings-loading">正在读取设置…</div>

    <div v-else class="live-settings-scroll">
      <p v-if="error" class="live-settings-error">{{ error }}</p>

      <section class="live-settings-section">
        <div class="live-settings-section-head">
          <h3>基础信息</h3>
          <span>卡片与直播间顶部展示</span>
        </div>
        <div class="live-settings-grid">
          <label class="live-settings-field is-avatar">
            <span>头像</span>
            <input v-model="form.avatar" maxlength="8" placeholder="🎙️" />
          </label>
          <label class="live-settings-field">
            <span>直播间名称</span>
            <input v-model="form.name" maxlength="40" placeholder="例如：深夜电台" />
          </label>
          <label class="live-settings-field is-wide">
            <span>主播名</span>
            <input v-model="form.host_name" maxlength="40" placeholder="例如：苏晚" />
          </label>
          <label class="live-settings-field is-wide">
            <span>直播标题</span>
            <input v-model="form.title" maxlength="120" placeholder="一句话说明本场直播" />
          </label>
          <label class="live-settings-field is-wide">
            <span>话题标签</span>
            <input v-model="form.topic" maxlength="100" placeholder="用 / 分隔，例如：深夜电台 / 听众来信" />
          </label>
        </div>
      </section>

      <section class="live-settings-section">
        <div class="live-settings-section-head">
          <h3>主题与内容梗概</h3>
          <span>会写入主播的每轮提示词</span>
        </div>
        <label class="live-settings-field is-wide">
          <span>内容梗概</span>
          <textarea
            v-model="form.synopsis"
            rows="4"
            maxlength="600"
            placeholder="这场直播大致会聊什么、主播此刻在做什么，帮助主播保持内容连贯。"
          ></textarea>
        </label>
      </section>

      <section class="live-settings-section">
        <div class="live-settings-section-head">
          <h3>观众与弹幕偏好</h3>
          <span>只影响展示，不改变已产生的聊天记录</span>
        </div>
        <div class="live-settings-grid">
          <label class="live-settings-field">
            <span>观众数基数</span>
            <input v-model.number="form.viewers_base" type="number" min="0" max="10000000" />
          </label>
          <label class="live-settings-field">
            <span>点赞数基数</span>
            <input v-model.number="form.likes_base" type="number" min="0" max="100000000" />
          </label>
          <label class="live-settings-switch-row is-wide">
            <span>
              <b>展示热心观众弹幕</b>
              <small>关闭后直播间仍会生成弹幕，但详情页不展示</small>
            </span>
            <span class="live-switch">
              <input v-model="form.show_danmaku" type="checkbox" />
              <i></i>
            </span>
          </label>
        </div>
      </section>

      <section class="live-settings-section">
        <div class="live-settings-section-head">
          <h3>保留字段</h3>
          <span>作为每轮回复的第 5 项一起展示，最多 12 个</span>
        </div>
        <div class="live-reserved-editor">
          <div v-for="(f, i) in form.reserved_fields" :key="i" class="live-reserved-row">
            <input v-model="f.label" class="live-field-label" placeholder="字段名" maxlength="30" />
            <input v-model="f.value" class="live-field-value" placeholder="字段值" maxlength="120" />
            <button title="删除" @click="removeReserved(i)"><Icon name="close" :size="14" /></button>
          </div>
          <button class="live-add-field" @click="addReserved">
            <Icon name="plus" :size="14" /> 添加字段
          </button>
        </div>
      </section>
    </div>
  </div>
</template>
