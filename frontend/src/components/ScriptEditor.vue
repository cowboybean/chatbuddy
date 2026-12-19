<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'

/**
 * V1.7 T1.79：自定义剧本创作 / 编辑页（D48）。
 * 与 chatbuddy.script/v1 同构：基础信息、用户角色、opening / gm_prompt、
 * roles / stages / clues / endings 可视化增删；字段校验、脏检查离开确认、
 * 保存并试玩、导出分享（本地 JSON 文件即分享）。
 */
const store = useAppStore()
const draft = ref(store.scriptEditorDraft || {})
const saving = ref(false)
const localError = ref('')

watch(() => store.scriptEditorDraft, (value) => {
  draft.value = value || {}
  ensureSystem()
  store.scriptEditorDirty = false
  localError.value = ''
})

watch(draft, () => { store.scriptEditorDirty = true }, { deep: true })

onMounted(() => {
  store.registerLeaveGuard(async () => {
    if (!store.scriptEditorDirty) return true
    return window.confirm('剧本还没保存，确定离开吗？未保存的修改会丢失。')
  })
})
onUnmounted(() => store.clearLeaveGuard())

const isEdit = computed(() => store.scriptEditorMode === 'edit')
const cfg = computed(() => store.scriptConfig || {})

// V1.7.1 剧本级「系统」设定：旧草稿 / 旧导入文件缺该字段时用出厂默认补齐
const FALLBACK_SYSTEM = {
  enabled: true, name: '系统',
  description: '场外提示系统，只依据当前剧情进度回答提问、给出可操作的下一步建议。',
  capabilities: '提示下一步可以做什么；解释当前局面、阶段目标与已获线索；复盘已有信息',
  restrictions: '不剧透角色秘密与结局；不替用户做决定；不虚构线索册之外的信息；不推进剧情轮次',
  prompt: '',
}
const systemDefault = computed(() => ({ ...FALLBACK_SYSTEM, ...(cfg.value.system_default || {}) }))
function ensureSystem() {
  const d = draft.value
  if (!d || typeof d !== 'object') return
  if (!d.system || typeof d.system !== 'object') d.system = { ...systemDefault.value }
  if (d.system.enabled === undefined) d.system.enabled = true
  if (!d.system.name) d.system.name = '系统'
}
ensureSystem()
const errors = computed(() => {
  const d = draft.value || {}
  const out = []
  if (!String(d.title || '').trim()) out.push('标题不能为空')
  if (!String(d.opening || '').trim()) out.push('开场旁白 opening 不能为空')
  if (!String(d.gm_prompt || '').trim()) out.push('主持人提示词 gm_prompt 不能为空')
  if (!(d.stages || []).length) out.push('至少需要 1 个阶段')
  if (!(d.endings || []).length) out.push('至少需要 1 个结局')
  const ids = new Map((d.clues || []).map((c) => [c.id, c]))
  for (const s of d.stages || []) {
    for (const cid of s.clue_ids || []) {
      const c = ids.get(cid)
      if (!c) out.push(`阶段 ${s.id} 引用了不存在的线索 ${cid}`)
      else if (c.stage_id && c.stage_id !== s.id) out.push(`线索 ${cid} 与阶段 ${s.id} 引用不一致`)
    }
  }
  for (const c of d.clues || []) {
    if (c.stage_id && !(d.stages || []).some((s) => s.id === c.stage_id)) {
      out.push(`线索 ${c.id} 引用了不存在的阶段 ${c.stage_id}`)
    }
  }
  if (cfg.value.max_roles && (d.roles || []).length > cfg.value.max_roles) out.push(`角色超过上限 ${cfg.value.max_roles}`)
  if (cfg.value.max_stages && (d.stages || []).length > cfg.value.max_stages) out.push(`阶段超过上限 ${cfg.value.max_stages}`)
  return out
})

function nextId(prefix, list) {
  const used = new Set((list || []).map((x) => x.id))
  let n = 1
  while (used.has(`${prefix}${n}`)) n += 1
  return `${prefix}${n}`
}

function addRole() {
  const d = draft.value
  d.roles = d.roles || []
  if ((cfg.value.max_roles || 8) <= d.roles.length) { store.showNotice('角色数量已达上限'); return }
  d.roles.push({ id: nextId('r', d.roles), name: '', avatar: '🎭', persona: '', secret: '' })
}
function addStage() {
  const d = draft.value
  d.stages = d.stages || []
  if ((cfg.value.max_stages || 8) <= d.stages.length) { store.showNotice('阶段数量已达上限'); return }
  d.stages.push({ id: nextId('s', d.stages), title: '', setting: '', goal: '', narration: '', max_rounds: 6, clue_ids: [] })
}
function addClue(stageId = '') {
  const d = draft.value
  d.clues = d.clues || []
  if ((cfg.value.max_clues || 24) <= d.clues.length) { store.showNotice('线索数量已达上限'); return }
  d.clues.push({ id: nextId('c', d.clues), name: '', description: '', stage_id: stageId })
}
function addEnding() {
  const d = draft.value
  d.endings = d.endings || []
  if ((cfg.value.max_endings || 6) <= d.endings.length) { store.showNotice('结局数量已达上限'); return }
  d.endings.push({ id: nextId('e', d.endings), title: '', narration: '', condition: '' })
}
function removeAt(key, index) {
  const list = draft.value[key] || []
  list.splice(index, 1)
  if (key === 'stages') {
    const alive = new Set((draft.value.stages || []).map((s) => s.id))
    ;(draft.value.clues || []).forEach((c) => { if (!alive.has(c.stage_id)) c.stage_id = '' })
  }
}
function toggleClue(stage, clueId) {
  const list = Array.isArray(stage.clue_ids) ? stage.clue_ids : (stage.clue_ids = [])
  const i = list.indexOf(clueId)
  if (i === -1) list.push(clueId)
  else list.splice(i, 1)
}
function cluesOfStage(stageId) {
  return (draft.value.clues || []).filter((c) => c.stage_id === stageId)
}

function definition() {
  const d = JSON.parse(JSON.stringify(draft.value || {}))
  delete d.id; delete d.is_builtin; delete d.created_at; delete d.updated_at
  delete d.has_history; delete d.session; delete d.mode; delete d.target_id
  if (!d.system || typeof d.system !== 'object') d.system = { ...systemDefault.value }
  return d
}

async function save() {
  if (errors.value.length) { localError.value = errors.value.slice(0, 4).join('；'); return false }
  saving.value = true
  const saved = await store.saveScriptDraft(definition())
  saving.value = false
  if (saved) { localError.value = ''; return true }
  localError.value = '保存失败，请检查字段与引用完整性'
  return false
}

async function saveAndPlay() {
  if (errors.value.length) { localError.value = errors.value.slice(0, 4).join('；'); return }
  saving.value = true
  const ok = await store.playScriptDraft()
  saving.value = false
  if (!ok) localError.value = '试玩失败，请先保存成功'
}

function exportShare() {
  const payload = {
    schema: cfg.value.schema || 'chatbuddy.script/v1',
    app: 'chatbuddy',
    exported_at: new Date().toISOString(),
    count: 1,
    scripts: [definition()],
  }
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  const safe = String(draft.value.title || '未命名剧本').replace(/[\\/:*?"<>|]/g, '_').slice(0, 40)
  a.href = url
  a.download = `chatbuddy-script-${safe}.json`
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 2000)
  store.showNotice('已导出剧本文件，可以直接发给别人导入')
}

async function back() {
  if (!(await store.canLeave())) return
  store.scriptEditorDirty = false
  store.scriptView = 'list'
  await store.loadScripts()
}
</script>

<template>
  <div class="script-editor">
    <div class="script-editor-head">
      <button class="live-back" title="返回剧本列表" @click="back"><Icon name="back" :size="20" /></button>
      <div class="script-editor-title">
        <h2>{{ isEdit ? '编辑剧本' : '创作新剧本' }}</h2>
        <p>{{ isEdit ? (draft.title || '未命名剧本') : '与 chatbuddy.script/v1 同构，导出即分享' }}</p>
      </div>
      <button class="script-btn-ghost" :disabled="saving" @click="exportShare">
        <Icon name="download" :size="14" /> 导出分享
      </button>
      <button class="script-btn-ghost" :disabled="saving" @click="save">
        <Icon name="check" :size="14" /> 保存
      </button>
      <button class="script-btn-primary" :disabled="saving" @click="saveAndPlay">
        <Icon name="send" :size="14" /> 保存并试玩
      </button>
    </div>

    <div class="script-editor-scroll">
      <div v-if="localError || errors.length" class="script-editor-error">
        <Icon name="info" :size="13" />
        <span>{{ localError || `${errors.length} 处待修正：${errors.slice(0, 3).join('；')}` }}</span>
      </div>

      <!-- 基础信息 -->
      <section class="live-settings-section">
        <div class="live-settings-section-head"><h3>基础信息</h3><span>* 为必填</span></div>
        <div class="live-settings-grid">
          <label class="live-settings-field"><span>标题 *</span><input v-model="draft.title" maxlength="60" placeholder="给故事起个名字" /></label>
          <label class="live-settings-field"><span>题材</span><input v-model="draft.genre" maxlength="60" placeholder="悬疑 / 推理 / 情感" /></label>
          <label class="live-settings-field is-avatar"><span>封面 emoji</span><input v-model="draft.cover" maxlength="8" placeholder="🎭" /></label>
          <label class="live-settings-field"><span>难度</span><input v-model="draft.difficulty" maxlength="20" placeholder="入门" /></label>
          <label class="live-settings-field"><span>作者</span><input v-model="draft.author" maxlength="40" placeholder="署名（可留空）" /></label>
          <label class="live-settings-field is-wide"><span>简介</span><textarea v-model="draft.summary" rows="2" maxlength="600" placeholder="一两句话，说清这是个什么故事"></textarea></label>
          <label class="live-settings-field is-wide"><span>用户扮演的角色</span><input v-model="draft.player_role" maxlength="300" placeholder="例如：受邀而来的记录人" /></label>
        </div>
      </section>

      <!-- 开场与主持人 -->
      <section class="live-settings-section">
        <div class="live-settings-section-head"><h3>开场与主持人</h3><span>opening / gm_prompt 必填</span></div>
        <div class="live-settings-grid">
          <label class="live-settings-field is-wide"><span>开场旁白 opening *</span><textarea v-model="draft.opening" rows="5" maxlength="4000" placeholder="第二人称旁白，交代场景、在场人物与那一夜发生的事"></textarea></label>
          <label class="live-settings-field is-wide"><span>主持人提示词 gm_prompt *</span><textarea v-model="draft.gm_prompt" rows="7" maxlength="4000" placeholder="规定模型兼旁白与全部 NPC、每轮 6 项 JSON 输出与 A/B 生成规则"></textarea></label>
        </div>
      </section>

      <!-- V1.7.1 系统设定：玩家用（称呼，问题）向场外系统求助 -->
      <section class="live-settings-section">
        <div class="live-settings-section-head">
          <h3>系统设定 system（V1.7.1）</h3>
          <span>玩家用（{{ draft.system?.name || '系统' }}，问题）向场外系统求助</span>
        </div>
        <p class="script-editor-tip">
          设定这个剧本里「系统」有什么功能、有什么限制。系统只依据当前阶段、已获线索与最近剧情回答，
          不推进剧情轮次；不剧透秘密与结局、不替用户做决定是不可放开的硬底线。
        </p>
        <div class="live-settings-grid">
          <label class="live-settings-switch-row is-wide">
            <span>
              <b>启用系统功能</b>
              <small>关闭后括号问法按普通剧情输入处理，不生成场外提示</small>
            </span>
            <span class="live-switch">
              <input v-model="draft.system.enabled" type="checkbox" />
              <i></i>
            </span>
          </label>
          <label class="live-settings-field"><span>系统称呼 / 触发词</span><input v-model="draft.system.name" maxlength="20" placeholder="系统" /></label>
          <label class="live-settings-field is-wide"><span>系统设定 description</span><textarea v-model="draft.system.description" rows="2" maxlength="300" placeholder="系统是什么、以什么身份回答"></textarea></label>
          <label class="live-settings-field is-wide"><span>有什么功能 capabilities</span><textarea v-model="draft.system.capabilities" rows="2" maxlength="1000" placeholder="例如：提示下一步；解释阶段目标；复盘已获线索"></textarea></label>
          <label class="live-settings-field is-wide"><span>有什么限制 restrictions</span><textarea v-model="draft.system.restrictions" rows="2" maxlength="1000" placeholder="例如：不提座钟；只用一句话回答"></textarea></label>
          <label class="live-settings-field is-wide"><span>补充设定 prompt</span><textarea v-model="draft.system.prompt" rows="2" maxlength="1000" placeholder="其他语气 / 格式 / 范围要求（可留空）"></textarea></label>
        </div>
      </section>

      <!-- 角色 -->
      <section class="live-settings-section">
        <div class="live-settings-section-head">
          <h3>角色 roles（{{ (draft.roles || []).length }} / {{ cfg.max_roles || 8 }}）</h3>
          <button class="live-add-field" @click="addRole"><Icon name="plus" :size="12" /> 添加角色</button>
        </div>
        <div v-for="(role, i) in (draft.roles || [])" :key="`role-${i}`" class="script-editor-item">
          <div class="script-editor-item-head">
            <b>角色 {{ i + 1 }} · {{ role.name || role.id }}</b>
            <button title="删除角色" @click="removeAt('roles', i)"><Icon name="trash" :size="14" /></button>
          </div>
          <div class="live-settings-grid">
            <label class="live-settings-field"><span>id</span><input v-model="role.id" maxlength="40" /></label>
            <label class="live-settings-field"><span>名字</span><input v-model="role.name" maxlength="40" /></label>
            <label class="live-settings-field is-avatar"><span>头像 emoji</span><input v-model="role.avatar" maxlength="8" /></label>
            <label class="live-settings-field is-wide"><span>人设 persona</span><textarea v-model="role.persona" rows="2" maxlength="600"></textarea></label>
            <label class="live-settings-field is-wide"><span>秘密 secret（只在结局前伏笔暗示）</span><textarea v-model="role.secret" rows="2" maxlength="600"></textarea></label>
          </div>
        </div>
      </section>

      <!-- 阶段 -->
      <section class="live-settings-section">
        <div class="live-settings-section-head">
          <h3>阶段 stages（{{ (draft.stages || []).length }} / {{ cfg.max_stages || 8 }}）</h3>
          <button class="live-add-field" @click="addStage"><Icon name="plus" :size="12" /> 添加阶段</button>
        </div>
        <div v-for="(stage, i) in (draft.stages || [])" :key="`stage-${i}`" class="script-editor-item">
          <div class="script-editor-item-head">
            <b>阶段 {{ i + 1 }} · {{ stage.title || stage.id }}</b>
            <button title="删除阶段" @click="removeAt('stages', i)"><Icon name="trash" :size="14" /></button>
          </div>
          <div class="live-settings-grid">
            <label class="live-settings-field"><span>id</span><input v-model="stage.id" maxlength="40" /></label>
            <label class="live-settings-field"><span>标题</span><input v-model="stage.title" maxlength="60" /></label>
            <label class="live-settings-field"><span>本阶段最多轮次</span><input v-model.number="stage.max_rounds" type="number" min="1" :max="cfg.max_stage_rounds || 8" /></label>
            <label class="live-settings-field is-wide"><span>场景 setting</span><textarea v-model="stage.setting" rows="2" maxlength="600"></textarea></label>
            <label class="live-settings-field is-wide"><span>目标 goal（A/B 选项据此生成）</span><textarea v-model="stage.goal" rows="2" maxlength="600"></textarea></label>
            <label class="live-settings-field is-wide"><span>阶段旁白 narration</span><textarea v-model="stage.narration" rows="2" maxlength="600"></textarea></label>
          </div>
          <div class="script-editor-clues">
            <span class="script-editor-sub-label">本阶段线索（勾选后自动写入 clue_ids）：</span>
            <label v-for="clue in cluesOfStage(stage.id)" :key="clue.id" class="script-editor-clue-check">
              <input type="checkbox" :checked="(stage.clue_ids || []).includes(clue.id)" @change="toggleClue(stage, clue.id)" />
              {{ clue.id }} {{ clue.name || '未命名线索' }}
            </label>
            <button class="live-add-field" @click="addClue(stage.id)"><Icon name="plus" :size="12" /> 加一条线索</button>
          </div>
        </div>
      </section>

      <!-- 线索 -->
      <section class="live-settings-section">
        <div class="live-settings-section-head">
          <h3>线索 clues（{{ (draft.clues || []).length }} / {{ cfg.max_clues || 24 }}）</h3>
          <button class="live-add-field" @click="addClue()"><Icon name="plus" :size="12" /> 添加线索</button>
        </div>
        <div v-for="(clue, i) in (draft.clues || [])" :key="`clue-${i}`" class="script-editor-item">
          <div class="script-editor-item-head">
            <b>线索 {{ i + 1 }} · {{ clue.name || clue.id }}</b>
            <button title="删除线索" @click="removeAt('clues', i)"><Icon name="trash" :size="14" /></button>
          </div>
          <div class="live-settings-grid">
            <label class="live-settings-field"><span>id</span><input v-model="clue.id" maxlength="40" /></label>
            <label class="live-settings-field"><span>名称</span><input v-model="clue.name" maxlength="60" /></label>
            <label class="live-settings-field"><span>所属阶段 stage_id</span>
              <select v-model="clue.stage_id">
                <option value="">（未指定）</option>
                <option v-for="s in (draft.stages || [])" :key="s.id" :value="s.id">{{ s.id }} {{ s.title }}</option>
              </select>
            </label>
            <label class="live-settings-field is-wide"><span>描述 description</span><textarea v-model="clue.description" rows="2" maxlength="600"></textarea></label>
          </div>
        </div>
      </section>

      <!-- 结局 -->
      <section class="live-settings-section">
        <div class="live-settings-section-head">
          <h3>结局 endings（{{ (draft.endings || []).length }} / {{ cfg.max_endings || 6 }}）</h3>
          <button class="live-add-field" @click="addEnding"><Icon name="plus" :size="12" /> 添加结局</button>
        </div>
        <div v-for="(ending, i) in (draft.endings || [])" :key="`ending-${i}`" class="script-editor-item">
          <div class="script-editor-item-head">
            <b>结局 {{ i + 1 }} · {{ ending.title || ending.id }}</b>
            <button title="删除结局" @click="removeAt('endings', i)"><Icon name="trash" :size="14" /></button>
          </div>
          <div class="live-settings-grid">
            <label class="live-settings-field"><span>id</span><input v-model="ending.id" maxlength="40" /></label>
            <label class="live-settings-field"><span>标题</span><input v-model="ending.title" maxlength="60" /></label>
            <label class="live-settings-field is-wide"><span>判定条件 condition</span><input v-model="ending.condition" maxlength="400" placeholder="例如：clues_found 不少于 4 条，且用户认定那封信是求救" /></label>
            <label class="live-settings-field is-wide"><span>结局旁白 narration</span><textarea v-model="ending.narration" rows="4" maxlength="1200"></textarea></label>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>
