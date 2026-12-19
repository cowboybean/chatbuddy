<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'
import ScriptImport from './ScriptImport.vue'

/**
 * V1.7 T1.78：剧本杀列表页。
 * 工具栏：创作 / 导入 / 导出（含删除管理）；卡片显示内置标记与「继续游玩」存档标记。
 */
const store = useAppStore()
const fileInput = ref(null)
const selected = ref([])
const managerBusy = ref(false)

onMounted(() => {
  store.loadScriptConfig()
  store.loadScripts()
})

watch(() => store.scriptManagerOpen, async (open) => {
  if (!open) return
  await store.loadScripts()
  selected.value = store.scripts.map((item) => item.id)
})

const allSelected = computed(() => store.scripts.length > 0 && selected.value.length === store.scripts.length)

function toggleAll(event) {
  selected.value = event.target.checked ? store.scripts.map((item) => item.id) : []
}

function pickFile() { fileInput.value?.click() }

/** 兼容导出文件整体 { schema, scripts }、纯数组、单个剧本对象三种写法。 */
function normalizeFile(parsed) {
  if (Array.isArray(parsed)) return parsed
  if (parsed && Array.isArray(parsed.scripts)) return parsed.scripts
  if (parsed && typeof parsed === 'object' && (parsed.title || parsed.opening)) return [parsed]
  return []
}

function cleanScript(raw) {
  const src = raw && typeof raw === 'object' ? raw : {}
  const arr = (key) => (Array.isArray(src[key]) ? src[key] : [])
  return {
    title: String(src.title || '').trim().slice(0, 60),
    genre: String(src.genre || '').trim().slice(0, 60),
    cover: String(src.cover || '🎭').trim().slice(0, 8) || '🎭',
    summary: String(src.summary || '').trim().slice(0, 600),
    author: String(src.author || '').trim().slice(0, 40),
    difficulty: String(src.difficulty || '入门').trim().slice(0, 20),
    player_role: String(src.player_role || '').trim().slice(0, 300),
    opening: String(src.opening || '').trim().slice(0, 4000),
    gm_prompt: String(src.gm_prompt || '').trim().slice(0, 4000),
    roles: arr('roles').slice(0, 8).map((r) => ({
      id: String(r?.id || '').slice(0, 40),
      name: String(r?.name || '').slice(0, 40),
      avatar: String(r?.avatar || '🎭').slice(0, 8),
      persona: String(r?.persona || '').slice(0, 600),
      secret: String(r?.secret || '').slice(0, 600),
    })),
    stages: arr('stages').slice(0, 8).map((s) => ({
      id: String(s?.id || '').slice(0, 40),
      title: String(s?.title || '').slice(0, 60),
      setting: String(s?.setting || '').slice(0, 600),
      goal: String(s?.goal || '').slice(0, 600),
      narration: String(s?.narration || '').slice(0, 600),
      max_rounds: Math.max(1, Number(s?.max_rounds) || 6),
      clue_ids: Array.isArray(s?.clue_ids) ? s.clue_ids.map(String).slice(0, 24) : [],
    })),
    clues: arr('clues').slice(0, 24).map((c) => ({
      id: String(c?.id || '').slice(0, 40),
      name: String(c?.name || '').slice(0, 60),
      description: String(c?.description || '').slice(0, 600),
      stage_id: String(c?.stage_id || '').slice(0, 40),
    })),
    endings: arr('endings').slice(0, 6).map((e) => ({
      id: String(e?.id || '').slice(0, 40),
      title: String(e?.title || '').slice(0, 60),
      narration: String(e?.narration || '').slice(0, 1200),
      condition: String(e?.condition || '').slice(0, 400),
    })),
    sort: Math.max(0, Number(src.sort) || 0),
  }
}

async function onFileChange(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file) return
  if (file.size > (store.scriptConfig.max_import_bytes || 262144)) {
    store.showNotice('文件超过导入大小上限（256 KB）')
    return
  }
  let parsed = null
  try { parsed = JSON.parse(await file.text()) } catch {
    store.showNotice('这个文件不是有效的 JSON，导入失败')
    return
  }
  const items = normalizeFile(parsed).map(cleanScript).filter((x) => x.title)
  if (!items.length) { store.showNotice('文件里没有可导入的剧本'); return }
  await store.loadScripts()
  const byTitle = new Map(store.scripts.map((s) => [s.title, s]))
  store.scriptImportItems = items.map((data, index) => {
    const same = byTitle.get(data.title)
    return {
      key: `${index}-${data.title}`,
      data,
      conflictId: same && !same.is_builtin ? same.id : '',
      conflictName: same?.title || '',
      builtinConflict: !!same?.is_builtin,
      mode: 'rename',
      selected: true,
      errors: [],
    }
  })
  store.scriptImportFileName = file.name
  store.scriptImportOpen = true
}

function filename() {
  const now = new Date()
  const pad = (n) => String(n).padStart(2, '0')
  return `chatbuddy-scripts-${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}`
    + `-${pad(now.getHours())}${pad(now.getMinutes())}.json`
}

async function doExport() {
  if (!selected.value.length) return
  managerBusy.value = true
  const data = await store.exportScripts(selected.value)
  managerBusy.value = false
  if (!data) return
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename()
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 2000)
  store.showNotice(`已导出 ${data.count} 个剧本`)
  store.scriptManagerOpen = false
}

async function remove(item) {
  if (!window.confirm(`确定删除「${item.title}」？该剧本的游玩记录会一起删除，且不可恢复。`)) return
  managerBusy.value = true
  const ok = await store.deleteScriptById(item.id)
  managerBusy.value = false
  if (ok) selected.value = selected.value.filter((id) => id !== item.id)
}
</script>

<template>
  <div class="script-list-wrap">
    <div class="script-list-head">
      <div>
        <h2>剧本杀 · 挑一个故事</h2>
        <p>预设体验、导入分享，或自己写一个剧本；进度与线索册都会留在本机</p>
      </div>
      <span v-if="store.scriptConfig.schema" class="script-format-tag">{{ store.scriptConfig.schema }}</span>
    </div>

    <div class="live-toolbar">
      <button class="live-tool-btn is-primary" @click="store.startCreateScript()">
        <Icon name="plus" :size="14" /><span>创作剧本</span>
      </button>
      <button class="live-tool-btn" @click="pickFile">
        <Icon name="upload" :size="14" /><span>导入</span>
      </button>
      <button class="live-tool-btn" @click="store.scriptManagerOpen = true">
        <Icon name="download" :size="14" /><span>导出 / 管理</span>
      </button>
      <input
        ref="fileInput"
        class="live-file-input"
        type="file"
        accept="application/json,.json"
        @change="onFileChange"
      />
    </div>

    <div v-if="!store.scripts.length" class="script-list-empty">
      <Icon name="script" :size="40" />
      <p>还没有剧本，点「创作剧本」写第一个，或导入别人分享的 JSON</p>
    </div>

    <div v-else class="script-card-grid">
      <div v-for="item in store.scripts" :key="item.id" class="script-card">
        <button class="script-card-main" :disabled="store.scriptEntering" @click="store.openScript(item.id)">
          <div class="script-card-cover">
            <span class="script-card-cover-emoji">{{ item.cover || '🎭' }}</span>
            <span class="script-card-tag" :class="{ 'is-custom': !item.is_builtin }">
              {{ item.is_builtin ? '系统预设' : '自定义' }}
            </span>
          </div>
          <div class="script-card-body">
            <h3>{{ item.title }}</h3>
            <p class="script-card-meta">{{ item.genre }} · {{ item.difficulty }} · {{ item.author || '本地创作' }}</p>
            <p class="script-card-summary">{{ item.summary || '（暂无简介）' }}</p>
            <p class="script-card-hint">
              <Icon name="info" :size="12" /> 你扮演：{{ item.player_role || '在场者' }}
            </p>
          </div>
          <span class="script-card-enter">
            {{ item.has_history ? '继续游玩 / 重新开始' : '开始体验' }}
            <Icon name="back" :size="13" />
          </span>
        </button>
        <button
          v-if="!item.is_builtin"
          class="script-card-edit"
          title="编辑这个剧本"
          @click="store.startEditScript(item.id)"
        >
          <Icon name="edit" :size="14" />
        </button>
      </div>
    </div>

    <ScriptImport />

    <!-- 导出 / 管理弹层（导出 JSON 与删除自定义剧本） -->
    <div v-if="store.scriptManagerOpen" class="live-modal-mask" @click.self="store.scriptManagerOpen = false">
      <div class="live-modal live-modal-manager">
        <h3>导出 / 管理剧本</h3>
        <p class="live-import-sub">勾选要导出的剧本，导出为 chatbuddy.script/v1 JSON，别人可以在「导入」里还原。只含剧本定义，不含游玩记录。</p>
        <label class="live-import-all">
          <input type="checkbox" :checked="allSelected" @change="toggleAll" />
          <span>全选（已选 {{ selected.length }} / {{ store.scripts.length }}）</span>
        </label>
        <div class="live-manager-list">
          <div v-for="item in store.scripts" :key="item.id" class="live-manager-item">
            <label class="live-import-check">
              <input v-model="selected" type="checkbox" :value="item.id" />
            </label>
            <span class="live-import-avatar">{{ item.cover || '🎭' }}</span>
            <div class="live-manager-main">
              <div class="live-import-name">
                <b>{{ item.title }}</b>
                <span class="live-import-tag" :class="{ 'is-custom': !item.is_builtin }">
                  {{ item.is_builtin ? '内置' : '自定义' }}
                </span>
              </div>
              <p>{{ item.genre }} · {{ item.difficulty }}</p>
            </div>
            <button
              v-if="!item.is_builtin"
              class="live-manager-del"
              title="删除这个剧本"
              :disabled="managerBusy"
              @click="remove(item)"
            >
              <Icon name="trash" :size="15" />
            </button>
          </div>
        </div>
        <div class="live-modal-actions">
          <button class="live-modal-cancel" @click="store.scriptManagerOpen = false">取消</button>
          <button class="live-modal-primary" :disabled="managerBusy || !selected.length" @click="doExport">
            {{ managerBusy ? '处理中…' : `导出选中 ${selected.length} 个` }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
