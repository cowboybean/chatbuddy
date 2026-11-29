<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useAppStore } from '../stores'
import * as api from '../api'
import Icon from './Icon.vue'
import Avatar from './Avatar.vue'
import { AVATARS, GENDERS, RELATIONS, calcAge, todayStr } from '../shared'

/**
 * 右侧内容区 · 伴侣详情面板（D 模块 / D4）：全字段查看与编辑。
 * V1.2：增生日与自动年龄（D8）；移除「我的昵称」（已迁至用户档案，D7 / D10）。
 */
const store = useAppStore()

const blank = () => ({
  name: '', alias: '', avatar: '🙂', tagline: '', call_me: '',
  birthday: '', relations: [], impression: '', affinity: 50,
  gender: '保密', personality_id: 'default',
})
const form = ref(blank())
const meta = ref({})
const original = ref('')
const loading = ref(false)
const saving = ref(false)

const dirty = computed(() => JSON.stringify(form.value) !== original.value)
const isDefault = computed(() => Boolean(meta.value.is_default))
// V1.2：生日即时推导年龄（不手填）；保存后以服务端 age 为准
const age = computed(() => calcAge(form.value.birthday))
const maxBirthday = todayStr()

function signature(value) { return JSON.stringify(value) }

async function load() {
  if (!store.selectedProfileId) return
  loading.value = true
  try {
    const res = await api.getProfile(store.selectedProfileId)
    const p = res.data || {}
    form.value = {
      name: p.name || '', alias: p.alias || '', avatar: p.avatar || '🙂',
      tagline: p.tagline || '', call_me: p.call_me || '',
      birthday: p.birthday || '', relations: p.relations || [],
      impression: p.impression || '', affinity: p.affinity ?? 50,
      gender: p.gender || '保密', personality_id: p.personality_id || 'default',
    }
    meta.value = {
      created_at: p.created_at, updated_at: p.updated_at, source: p.source,
      preset_id: p.preset_id, system_prompt: p.system_prompt,
      personality_name: p.personality_name, is_default: p.is_default,
    }
    original.value = signature(form.value)
  } catch (err) {
    store.showNotice(err.message || '档案加载失败')
  } finally {
    loading.value = false
  }
}

function toggleRelation(value) {
  const list = [...form.value.relations]
  const index = list.indexOf(value)
  if (index >= 0) list.splice(index, 1)
  else list.push(value)
  form.value.relations = list
}

async function save() {
  const name = (form.value.name || '').trim()
  if (!name) { store.showNotice('姓名不能为空'); return }
  saving.value = true
  try {
    const res = await store.saveProfile(store.selectedProfileId, { ...form.value, name })
    form.value.name = res.name
    meta.value.system_prompt = res.system_prompt
    meta.value.updated_at = res.updated_at
    original.value = signature(form.value)
  } catch (err) {
    store.showNotice(err.message || '保存失败')
  } finally {
    saving.value = false
  }
}

function revert() {
  form.value = JSON.parse(original.value)
  store.showNotice('已撤销未保存的修改')
}

async function remove() {
  if (isDefault.value) { store.showNotice('默认伴侣不可删除'); return }
  if (!window.confirm('确定删除这位伴侣吗？其关联会话会转交给默认伴侣（消息不会删除）。')) return
  try {
    await store.removeProfile(store.selectedProfileId)
  } catch (err) {
    store.showNotice(err.message || '删除失败')
  }
}

async function startChat() {
  if (!(await store.canLeave())) return
  try {
    const result = await store.newSession(store.selectedProfileId)
    if (!result) return
    store.showNotice(result.reused ? '已打开 TA 的现有会话' : '已发起新会话')
  } catch (err) {
    store.showNotice(err.message || '发起会话失败')
  }
}

function close() {
  if (!dirty.value) { store.openChat(); return }
  if (window.confirm('档案有未保存的修改，确定离开吗？')) store.openChat()
}

onMounted(() => {
  load()
  store.registerLeaveGuard(() => {
    if (!dirty.value) return true
    return window.confirm('档案有未保存的修改，确定离开吗？')
  })
})
onUnmounted(() => store.clearLeaveGuard())
</script>

<template>
  <div class="wx-detail-wrap">
    <div class="wx-detail-mask" @click="close"></div>
    <div class="wx-detail-panel">
      <header class="wx-panel-head">
        <button class="wx-back" title="返回" @click="close"><Icon name="back" :size="20" /></button>
        <h2>伴侣详情</h2>
        <span v-if="dirty" class="dirty-tag">未保存</span>
        <div class="head-spacer"></div>
        <button class="head-text-btn" @click="close"><Icon name="close" :size="18" /></button>
      </header>

      <div class="wx-detail-scroll">
        <div v-if="loading" class="detail-loading">正在读取档案…</div>

        <template v-else>
          <!-- 名片头部 -->
          <div class="detail-hero">
            <Avatar :text="form.avatar" :size="68" />
            <div class="hero-text">
              <h3>{{ form.name || '未命名伴侣' }}</h3>
              <p>{{ form.tagline || '还没有一句话设定' }}</p>
              <div class="hero-tags">
                <span v-if="isDefault" class="tag-default">默认伴侣</span>
                <span class="tag-soft">{{ meta.personality_name || '未设置性格' }}</span>
                <span v-if="form.gender !== '保密'" class="tag-soft">{{ form.gender }}</span>
                <span v-if="age !== null" class="tag-soft">{{ age }} 岁</span>
                <span class="tag-soft">好感度 {{ form.affinity }}</span>
              </div>
            </div>
          </div>

          <!-- 头像选择 -->
          <section class="detail-section">
            <h4>头像</h4>
            <div class="avatar-picker">
              <button
                v-for="item in AVATARS" :key="item"
                :class="{ active: form.avatar === item }"
                @click="form.avatar = item"
              >{{ item }}</button>
            </div>
          </section>

          <!-- 基础信息 -->
          <section class="detail-section">
            <h4>基础信息</h4>
            <div class="form-grid">
              <label class="form-field">
                <span>姓名 <b>*</b></span>
                <input v-model="form.name" type="text" maxlength="30" placeholder="伴侣的名字" />
              </label>
              <label class="form-field">
                <span>备注名</span>
                <input v-model="form.alias" type="text" maxlength="30" placeholder="你给 TA 的备注" />
              </label>
              <label class="form-field">
                <span>TA 对我的称呼</span>
                <input v-model="form.call_me" type="text" maxlength="30" placeholder="例如：阿牛" />
              </label>
              <label class="form-field">
                <span>性别</span>
                <select v-model="form.gender">
                  <option v-for="g in GENDERS" :key="g" :value="g">{{ g }}</option>
                </select>
              </label>
              <!-- V1.2：生日（不手填年龄，自动推导；未来日期由后端校验拒绝） -->
              <label class="form-field">
                <span>生日 <small>出生年月日</small></span>
                <div class="birthday-row">
                  <input v-model="form.birthday" type="date" :max="maxBirthday" />
                  <span class="age-badge" :class="{ empty: age === null }">{{ age === null ? '年龄未知' : `${age} 岁` }}</span>
                </div>
              </label>
              <label class="form-field wide">
                <span>一句话设定</span>
                <input v-model="form.tagline" type="text" maxlength="120" placeholder="用一句话描述这位伴侣" />
              </label>
              <label class="form-field wide">
                <span>当前人物性格</span>
                <select v-model="form.personality_id">
                  <option v-for="preset in store.presets" :key="preset.id" :value="preset.id">
                    {{ preset.name }} · {{ preset.description }}
                  </option>
                </select>
              </label>
            </div>
          </section>

          <!-- 关系 / 好感度 -->
          <section class="detail-section">
            <h4>与我的关系 <small>可多选</small></h4>
            <div class="chip-row">
              <button
                v-for="item in RELATIONS" :key="item"
                class="chip" :class="{ active: form.relations.includes(item) }"
                @click="toggleRelation(item)"
              >
                <Icon v-if="form.relations.includes(item)" name="check" :size="13" />{{ item }}
              </button>
            </div>
            <div class="affinity-row">
              <span>好感度</span>
              <input v-model.number="form.affinity" type="range" min="0" max="100" step="1" />
              <b>{{ form.affinity }}</b>
            </div>
          </section>

          <!-- 梦境预留 -->
          <section class="detail-section">
            <h4>TA 对我的印象 <small>梦境字段预留</small></h4>
            <textarea
              v-model="form.impression" rows="3" maxlength="500"
              placeholder="可以手填，也可以留空"
            ></textarea>
            <p class="field-hint">
              V1.1 只提供读写与展示，不会依据对话自动更新；「梦境」作为后续独立能力规划。
            </p>
          </section>

          <!-- 只读信息 -->
          <section class="detail-section">
            <h4>档案信息</h4>
            <div class="readonly-grid">
              <div><span>添加时间</span><b>{{ (meta.created_at || '').slice(0, 16).replace('T', ' ') || '—' }}</b></div>
              <div><span>来源</span><b>{{ meta.source === 'preset' ? '预置伴侣库' : '手动添加' }}</b></div>
              <div><span>预置 id</span><b>{{ meta.preset_id || '—' }}</b></div>
              <div><span>最近更新</span><b>{{ (meta.updated_at || '').slice(0, 16).replace('T', ' ') || '—' }}</b></div>
            </div>
          </section>

          <!-- system_prompt 预览 -->
          <section class="detail-section">
            <h4>编译后的 system_prompt <small>每轮重新注入</small></h4>
            <div class="prompt-preview">{{ meta.system_prompt || '—' }}</div>
          </section>
        </template>
      </div>

      <footer class="wx-detail-foot">
        <button class="btn-danger" :disabled="isDefault" title="默认伴侣不可删除" @click="remove">
          <Icon name="trash" :size="16" /> 删除
        </button>
        <div class="foot-spacer"></div>
        <button class="btn-ghost" :disabled="!dirty" @click="revert">撤销</button>
        <button class="btn-ghost" @click="startChat"><Icon name="chat" :size="16" /> 发起会话</button>
        <button class="btn-primary" :disabled="saving || !dirty" @click="save">
          {{ saving ? '保存中…' : '保存' }}
        </button>
      </footer>
    </div>
  </div>
</template>
