<script setup>
import { computed, ref } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'
import { todayStr } from '../shared'

/** 右侧内容区 · 添加伴侣表单（E 模块 / T1.24）：基础信息 + 初始人物性格。 */
const store = useAppStore()
const RELATIONS = ['情侣', '朋友', '同学', '同事', '邻居', '其他']
const GENDERS = ['女', '男', '保密']
const AVATARS = ['🙂', '🌿', '🌸', '🌙', '🍃', '✨', '🍊', '☕', '🧸', '🌊', '📖', '🎧', '🕊️', '🥂', '🐻', '🍡']
// V1.2：生日不得晚于今天（后端同样校验）
const maxBirthday = todayStr()

// V1.2：my_nickname 已迁至用户档案，添加表单改为「生日」
const form = ref({
  name: '', alias: '', avatar: '🙂', tagline: '', call_me: '',
  birthday: '', relations: ['朋友'], impression: '', affinity: 50,
  gender: '保密', personality_id: 'default', source: 'manual',
})
const submitting = ref(false)
const valid = computed(() => (form.value.name || '').trim().length > 0)

function toggleRelation(value) {
  const list = [...form.value.relations]
  const index = list.indexOf(value)
  if (index >= 0) list.splice(index, 1)
  else list.push(value)
  form.value.relations = list
}

async function submit() {
  if (!valid.value || submitting.value) return
  submitting.value = true
  try {
    const created = await store.addProfile({ ...form.value, name: form.value.name.trim() })
    await store.openProfile(created.id)
  } catch (err) {
    store.showNotice(err.message || '添加失败')
  } finally {
    submitting.value = false
  }
}

function cancel() { store.switchNav('contacts'); store.contentRoute = 'empty' }
</script>

<template>
  <div class="wx-form-panel">
    <header class="wx-panel-head">
      <button class="wx-back" title="返回" @click="cancel"><Icon name="back" :size="20" /></button>
      <h2>添加伴侣</h2>
      <div class="head-spacer"></div>
      <button class="head-text-btn" title="关闭" @click="cancel"><Icon name="close" :size="18" /></button>
    </header>

    <div class="wx-form-scroll">
      <div class="form-intro">
        <span class="intro-icon"><Icon name="sparkle" :size="22" /></span>
        <div>
          <h3>创建一位新的伴侣</h3>
          <p>档案会保存在本机，并编译进每轮对话的 system_prompt，保证多轮一致。</p>
        </div>
      </div>

      <section class="detail-section">
        <h4>选一个头像</h4>
        <div class="avatar-picker">
          <button
            v-for="item in AVATARS" :key="item"
            :class="{ active: form.avatar === item }" @click="form.avatar = item"
          >{{ item }}</button>
        </div>
      </section>

      <section class="detail-section">
        <h4>基础信息</h4>
        <div class="form-grid">
          <label class="form-field">
            <span>姓名 <b>*</b></span>
            <input v-model="form.name" type="text" maxlength="30" placeholder="给 TA 起个名字" />
          </label>
          <label class="form-field">
            <span>备注名</span>
            <input v-model="form.alias" type="text" maxlength="30" placeholder="可选" />
          </label>
          <label class="form-field">
            <span>TA 对我的称呼</span>
            <input v-model="form.call_me" type="text" maxlength="30" placeholder="例如：阿牛" />
          </label>
          <label class="form-field">
            <span>生日 <small>可选，出生年月日</small></span>
            <input v-model="form.birthday" type="date" :max="maxBirthday" />
          </label>
          <label class="form-field">
            <span>性别</span>
            <select v-model="form.gender">
              <option v-for="g in GENDERS" :key="g" :value="g">{{ g }}</option>
            </select>
          </label>
          <label class="form-field wide">
            <span>一句话设定</span>
            <input v-model="form.tagline" type="text" maxlength="120" placeholder="用一句话描述这位伴侣" />
          </label>
          <label class="form-field wide">
            <span>初始人物性格 <b>*</b></span>
            <select v-model="form.personality_id">
              <option v-for="preset in store.presets" :key="preset.id" :value="preset.id">
                {{ preset.name }} · {{ preset.description }}
              </option>
            </select>
          </label>
        </div>
      </section>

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
          <span>初始好感度</span>
          <input v-model.number="form.affinity" type="range" min="0" max="100" step="1" />
          <b>{{ form.affinity }}</b>
        </div>
      </section>

      <section class="detail-section">
        <h4>TA 对我的印象 <small>梦境字段预留，可留空</small></h4>
        <textarea v-model="form.impression" rows="3" maxlength="500" placeholder="可以手填，V1.1 不会自动更新"></textarea>
      </section>
    </div>

    <footer class="wx-detail-foot">
      <div class="foot-spacer"></div>
      <button class="btn-ghost" @click="cancel">取消</button>
      <button class="btn-primary" :disabled="!valid || submitting" @click="submit">
        {{ submitting ? '添加中…' : '添加伴侣' }}
      </button>
    </footer>
  </div>
</template>
