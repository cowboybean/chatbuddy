<script setup>
import { computed, ref, watch } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'

/**
 * V1.7 T1.78：剧本导入预览弹层（D47）。
 * 本地先做 schema / 必填 / 数量 / 引用完整性提示，后端再按同一份口径严格校验；
 * 同名逐条选「重命名新建 / 覆盖本地」，内置剧本不可覆盖，默认一律新建副本。
 */
const store = useAppStore()
const submitting = ref(false)
const choiceAll = ref('')

const items = computed(() => store.scriptImportItems)
const selectedCount = computed(() => items.value.filter((it) => it.selected).length)
const conflictCount = computed(() => items.value.filter((it) => it.conflictId).length)
const errorCount = computed(() => items.value.reduce((n, it) => n + (it.errors || []).length, 0))

/** 与后端 clean_script_definition 同口径的轻量预检，只用于在界面上提前提示。 */
function validate(data) {
  const errs = []
  const cfg = store.scriptConfig || {}
  if (!data.title) errs.push('缺少标题')
  if (!data.opening) errs.push('缺少开场旁白 opening')
  if (!data.gm_prompt) errs.push('缺少主持人提示词 gm_prompt')
  if (!data.stages?.length) errs.push('stages 至少需要 1 个阶段')
  if (!data.endings?.length) errs.push('endings 至少需要 1 个结局')
  if (cfg.max_roles && (data.roles || []).length > cfg.max_roles) errs.push(`角色超过 ${cfg.max_roles} 个`)
  if (cfg.max_stages && (data.stages || []).length > cfg.max_stages) errs.push(`阶段超过 ${cfg.max_stages} 个`)
  if (cfg.max_clues && (data.clues || []).length > cfg.max_clues) errs.push(`线索超过 ${cfg.max_clues} 条`)
  if (cfg.max_endings && (data.endings || []).length > cfg.max_endings) errs.push(`结局超过 ${cfg.max_endings} 个`)
  const clueMap = new Map((data.clues || []).map((c) => [c.id, c]))
  for (const s of data.stages || []) {
    for (const cid of s.clue_ids || []) {
      if (!clueMap.has(cid)) errs.push(`阶段 ${s.id} 引用了不存在的线索 ${cid}`)
      else if (clueMap.get(cid).stage_id && clueMap.get(cid).stage_id !== s.id) {
        errs.push(`线索 ${cid} 与阶段 ${s.id} 双向引用不一致`)
      }
    }
  }
  for (const c of data.clues || []) {
    if (c.stage_id && !(data.stages || []).some((s) => s.id === c.stage_id)) {
      errs.push(`线索 ${c.id} 引用了不存在的阶段 ${c.stage_id}`)
    }
  }
  return errs
}

watch(() => store.scriptImportOpen, (open) => {
  if (!open) return
  choiceAll.value = ''
  items.value.forEach((it) => { it.errors = validate(it.data) })
})

function toggleAll(event) {
  const checked = event.target.checked
  items.value.forEach((it) => { it.selected = checked })
}
function setMode(it, mode) { it.mode = mode }
function applyAll(mode) {
  choiceAll.value = mode
  items.value.filter((it) => it.conflictId).forEach((it) => { it.mode = mode })
}
function close() {
  if (submitting.value) return
  store.scriptImportOpen = false
}

async function confirm() {
  const chosen = items.value.filter((it) => it.selected && !(it.errors || []).length)
  if (!chosen.length) return
  submitting.value = true
  const payload = {
    schema: store.scriptConfig.schema || 'chatbuddy.script/v1',
    exported_at: new Date().toISOString(),
    scripts: chosen.map((it) => ({
      ...it.data,
      mode: it.conflictId && it.mode === 'overwrite' ? 'overwrite' : 'create',
      ...(it.conflictId ? { target_id: it.conflictId } : {}),
    })),
  }
  const result = await store.importScriptItems(payload)
  submitting.value = false
  if (result) {
    store.scriptImportOpen = false
    store.scriptImportItems = []
  }
}
</script>

<template>
  <div v-if="store.scriptImportOpen" class="live-modal-mask" @click.self="close">
    <div class="live-modal live-modal-import">
      <h3>导入剧本</h3>
      <p class="live-import-sub">
        {{ store.scriptImportFileName || '导入文件' }} · 共 {{ items.length }} 个
        <span v-if="conflictCount">，其中 {{ conflictCount }} 个与本地同名</span>
      </p>
      <div v-if="errorCount" class="script-import-error">
        <Icon name="info" :size="13" /> 有 {{ errorCount }} 处格式问题，问题条目不会导入；请修正文件后重试
      </div>

      <div v-if="conflictCount" class="live-import-bulk">
        <span>同名处理：</span>
        <button :class="{ 'is-on': choiceAll === 'overwrite' }" @click="applyAll('overwrite')">全部覆盖</button>
        <button :class="{ 'is-on': choiceAll === 'rename' }" @click="applyAll('rename')">全部重命名</button>
      </div>

      <label class="live-import-all">
        <input type="checkbox" :checked="selectedCount === items.length" @change="toggleAll" />
        <span>全选（已选 {{ selectedCount }} / {{ items.length }}）</span>
      </label>

      <div class="live-import-list">
        <div v-for="it in items" :key="it.key" class="live-import-item" :class="{ 'is-off': !it.selected || it.errors?.length }">
          <label class="live-import-check">
            <input v-model="it.selected" type="checkbox" :disabled="!!it.errors?.length" />
          </label>
          <span class="live-import-avatar">{{ it.data.cover || '🎭' }}</span>
          <div class="live-import-main">
            <div class="live-import-name">
              <b>{{ it.data.title }}</b>
              <span v-if="it.conflictId" class="live-import-tag">与本地同名</span>
              <span v-else-if="it.builtinConflict" class="live-import-tag">与系统预设同名（将新建副本）</span>
            </div>
            <p>{{ it.data.genre }} · {{ it.data.difficulty }} · {{ it.data.author || '未署名' }}</p>
            <p v-if="it.data.summary" class="live-import-synopsis">{{ it.data.summary }}</p>
            <p class="script-import-meta">
              {{ (it.data.roles || []).length }} 角色 / {{ (it.data.stages || []).length }} 阶段 /
              {{ (it.data.clues || []).length }} 线索 / {{ (it.data.endings || []).length }} 结局
            </p>
            <div v-if="it.errors?.length" class="script-import-item-errors">
              <span v-for="(e, i) in it.errors" :key="i">{{ e }}</span>
            </div>
            <div v-if="it.conflictId" class="live-import-modes">
              <label :class="{ 'is-on': it.mode === 'rename' }">
                <input type="radio" :checked="it.mode === 'rename'" @change="setMode(it, 'rename')" />
                重命名新建
              </label>
              <label :class="{ 'is-on': it.mode === 'overwrite' }">
                <input type="radio" :checked="it.mode === 'overwrite'" @change="setMode(it, 'overwrite')" />
                覆盖本地「{{ it.conflictName }}」
              </label>
            </div>
          </div>
        </div>
      </div>

      <div class="live-modal-actions">
        <button class="live-modal-cancel" @click="close">取消</button>
        <button class="live-modal-primary" :disabled="submitting || !selectedCount || errorCount" @click="confirm">
          {{ submitting ? '导入中…' : `导入选中 ${selectedCount} 个` }}
        </button>
      </div>
    </div>
  </div>
</template>
