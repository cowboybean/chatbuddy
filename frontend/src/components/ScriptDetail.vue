<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'

/**
 * V1.7 T1.77：剧本杀游玩页（D44 / D45 / D46）。
 * 每轮 6 项结构化输出渲染为：旁白卡 + NPC 对白气泡 + 线索提示 + 阶段进度；
 * 底部固定三个交互位：A / B 由模型动态生成，点击即以其文案回复；
 * C 恒为输入框支持自定义回复。A/B 乐观渲染、生成中禁用、回复后焦点交还。
 */
const store = useAppStore()
const draft = ref('')
const feedEl = ref(null)
const inputEl = ref(null)
const clueOpen = ref(false)

const script = computed(() => store.scriptDetail || {})
const session = computed(() => store.scriptSession || {})
const finished = computed(() => session.value.status === 'finished' || !!store.scriptEnding)
const options = computed(() => store.scriptOptions || [])
const canSend = computed(() => !store.scriptBusy && !!session.value.id && !!draft.value.trim() && !finished.value)
const sysName = computed(() => store.scriptSystem?.name || '系统')
const composerPlaceholder = computed(() => {
  if (store.scriptBusy) return '正在推进剧情，说完这轮就能继续…'
  const tip = store.scriptSystem?.enabled === false
    ? '' : `；用（${sysName.value}，你的问题）向场外系统求助`
  return `自定义回复：想做什么、想问谁，直接写下来${tip}（Enter 发送，Shift+Enter 换行）`
})

// V1.7.1：称呼可由剧本 system.name 自定义；整条被括号包裹才识别，普通输入不受影响。
function escapeRe(s) {
  return String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}
function isSystemQuestion(text, name) {
  const key = escapeRe(String(name || '系统').trim() || '系统')
  return new RegExp(`^[（(]\\s*${key}\\s*[，,：:、\\s]`).test(text)
    || new RegExp(`^[（(]\\s*${key}\\s*[）)]$`).test(text)
}
const stageText = computed(() => {
  const s = session.value
  return `阶段 ${s.stage_no || 1} / ${s.stage_count || 1} · 本阶段第 ${s.stage_round || 0} 轮`
})
const clueText = computed(() => {
  const s = session.value
  return `线索 ${(s.clues_found || []).length} / ${s.clue_total || 0}`
})

watch(() => store.scriptMessages.length, async () => {
  await nextTick()
  if (feedEl.value) feedEl.value.scrollTop = feedEl.value.scrollHeight
})

// 回复结束（scriptBusy 由 true 回 false）后把焦点交还输入区；页面在后台时不抢焦点。
watch(() => store.scriptBusy, async (busy, wasBusy) => {
  if (busy || !wasBusy) return
  await nextTick()
  focusInput()
})

function focusInput() {
  const el = inputEl.value
  if (!el || el.disabled) return
  if (typeof document !== 'undefined' && document.hidden) return
  el.focus({ preventScroll: true })
}

// 头像位只接受短 emoji / 符号；模型偶发把 avatar 编成路径或文件名，
// 这里按说话人从剧本角色表恢复自带 emoji，再兜底 🎭，避免显示一串字符。
const BAD_AVATAR = /[A-Za-z0-9/\\._:{}\[\]"'`#<>=&-]/
function isAvatarEmoji(value) {
  const a = String(value || '').trim()
  return !!a && a.length <= 8 && !BAD_AVATAR.test(a) && /[^\x00-\x7F]/.test(a)
}
function npcAvatar(m) {
  if (isAvatarEmoji(m.avatar)) return String(m.avatar).trim()
  const role = (script.value.roles || []).find(
    (r) => r.name === m.speaker || r.id === m.speaker,
  )
  return isAvatarEmoji(role?.avatar) ? String(role.avatar).trim() : '🎭'
}

async function pickOption(optionId, text) {
  if (store.scriptBusy || finished.value || !text) return
  await store.sendScriptRound(optionId, text)
  await nextTick()
  focusInput()
}

async function send() {
  const text = draft.value.trim()
  if (!text || !canSend.value) return
  draft.value = ''
  const sys = store.scriptSystem
  if (sys?.enabled !== false && isSystemQuestion(text, sys?.name)) {
    await store.sendScriptSystem(text)
  } else {
    await store.sendScriptRound('free', text)
  }
  await nextTick()
  focusInput()
}

function onKeydown(e) {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() }
}

async function restart() {
  if (script.value.id) await store.enterScript(script.value.id, 'new')
}

function payloadOf(m) {
  return m.payload && typeof m.payload === 'object' ? m.payload : {}
}
function clueNames(ids) {
  const all = script.value.clues || []
  return (ids || []).map((id) => all.find((c) => c.id === id)?.name || id)
}
</script>

<template>
  <div class="script-play">
    <div class="script-play-head">
      <button class="live-back" title="退出剧本，返回列表" @click="store.leaveScript()">
        <Icon name="back" :size="20" />
      </button>
      <span class="script-play-cover">{{ script.cover || '🎭' }}</span>
      <div class="script-play-title">
        <h2>{{ script.title || '剧本' }}</h2>
        <p>{{ script.genre || '' }} · {{ script.difficulty || '' }} · {{ script.author || '' }}</p>
      </div>
      <button class="script-clue-btn" title="查看线索册" @click="clueOpen = true">
        <Icon name="folder" :size="15" /> 线索册
        <span>{{ (session.clues_found || []).length }}</span>
      </button>
    </div>

    <div class="script-stage-bar">
      <span class="script-stage-dot"></span>
      <span>{{ stageText }}</span>
      <span class="script-stage-sep">·</span>
      <span>{{ clueText }}</span>
      <span v-if="store.scriptBusy" class="script-stage-busy">{{ store.scriptHintBusy ? '系统正在查看剧情进度…' : '主持人正在组织下一轮…' }}</span>
    </div>

    <div ref="feedEl" class="script-feed">
      <div v-if="!store.scriptMessages.length" class="script-feed-empty">正在准备开场…</div>
      <template v-for="(m, index) in store.scriptMessages" :key="`${index}-${m.round_no}-${m.role}-${m.id || index}`">
        <!-- 用户：A / B 选项或 C 自定义输入，发出即上屏 -->
        <div v-if="m.role === 'user'" class="script-user-row" :class="{ 'is-pending': m.pending, 'is-failed': m.failed }">
          <div class="script-user-main">
            <div class="script-user-bubble">{{ m.content }}</div>
            <span v-if="m.pending" class="script-user-state">已发送 · 正在推进剧情</span>
            <span v-else-if="m.failed" class="script-user-state">未送达，可再说一次</span>
            <span v-else-if="m.trigger === 'option_a'" class="script-user-state">选择 A</span>
            <span v-else-if="m.trigger === 'option_b'" class="script-user-state">选择 B</span>
            <span v-else-if="m.trigger === 'system'" class="script-user-state">向{{ sysName }}提问 · 不推进剧情</span>
          </div>
          <span class="script-user-avatar">🙂</span>
        </div>

        <!-- 旁白：每轮 6 项结构化的主卡 -->
        <div v-else-if="m.role === 'narrator'" class="script-narration-card" :class="{ 'is-opening': !payloadOf(m).round_no }">
          <div class="script-narration-label">
            <Icon name="script" :size="13" />
            {{ payloadOf(m).round_no ? `第 ${payloadOf(m).round_no} 轮 · 旁白` : '开场旁白' }}
          </div>
          <p>{{ m.content }}</p>
          <div v-if="payloadOf(m).clue_updates?.length || payloadOf(m).stage_advance === 'next' || payloadOf(m).forced" class="script-narration-tags">
            <span v-for="(name, i) in clueNames(payloadOf(m).clue_updates)" :key="`c-${i}`" class="script-clue-chip">
              <Icon name="star" :size="11" /> 获得线索 · {{ name }}
            </span>
            <span v-if="payloadOf(m).stage_advance === 'next'" class="script-stage-chip">进入下一阶段</span>
            <span v-if="payloadOf(m).forced" class="script-forced-chip">剧情收敛</span>
          </div>
        </div>

        <!-- NPC 对白气泡 -->
        <div v-else-if="m.role === 'npc'" class="script-npc-row">
          <span class="script-npc-avatar">{{ npcAvatar(m) }}</span>
          <div class="script-npc-main">
            <b>{{ m.speaker || 'NPC' }}</b>
            <div class="script-npc-bubble">{{ m.content }}</div>
          </div>
        </div>

        <!-- V1.7.1 场外系统提示：与结局消息同为 role=system，靠 trigger / payload.type 区分 -->
        <div v-else-if="m.role === 'system' && (payloadOf(m).type === 'hint' || m.trigger === 'system')"
             class="script-hint-card" :class="{ 'is-pending': m.pending }">
          <div class="script-hint-head">
            <span class="script-hint-avatar">🧭</span>
            <b>{{ payloadOf(m).name || m.speaker || sysName }}</b>
            <span class="script-hint-tag">场外提示 · 不推进剧情</span>
          </div>
          <p :class="{ 'is-pending': m.pending }">{{ m.content }}</p>
          <div v-if="payloadOf(m).question" class="script-hint-q">问：{{ payloadOf(m).question }}</div>
        </div>

        <!-- 结局 -->
        <div v-else-if="m.role === 'system'" class="script-ending-card">
          <div class="script-ending-label">🏁 结局 · {{ m.payload?.title || '故事结束' }}</div>
          <p>{{ m.content }}</p>
        </div>
      </template>
    </div>

    <!-- 结局页：不再输出 A/B，改为重新开始 / 返回列表 -->
    <div v-if="finished" class="script-ending-panel">
      <div class="script-ending-panel-title">
        <Icon name="check" :size="16" /> 本局已结束 · {{ store.scriptEnding?.title || '故事结束' }}
      </div>
      <div class="script-ending-actions">
        <button class="script-btn-primary" :disabled="store.scriptEntering" @click="restart"><Icon name="refresh" :size="14" /> 重新开始</button>
        <button class="script-btn-ghost" @click="store.leaveScript()">返回剧本列表</button>
      </div>
    </div>

    <!-- A / B / C 三个交互位 -->
    <div v-else class="script-interact">
      <div class="script-options">
        <button
          v-for="opt in options"
          :key="opt.option_id"
          class="script-option"
          :class="`is-${opt.option_id}`"
          :disabled="store.scriptBusy || !session.id"
          @click="pickOption(`option_${opt.option_id}`, opt.text)"
        >
          <span class="script-option-key">{{ opt.option_id.toUpperCase() }}</span>
          <span class="script-option-text">{{ opt.text }}</span>
          <Icon name="send" :size="13" />
        </button>
        <div v-if="!options.length && !store.scriptBusy" class="script-options-empty">
          暂时没有候选行动，可以直接在下面输入你想做的事
        </div>
      </div>
      <div class="script-composer">
        <span class="script-composer-key" title="自定义回复">C</span>
        <textarea
          ref="inputEl"
          v-model="draft"
          class="script-input"
          rows="2"
          :placeholder="composerPlaceholder"
          :disabled="store.scriptBusy || !session.id"
          @keydown="onKeydown"
        ></textarea>
        <button class="script-send" :disabled="!canSend" @click="send">
          <Icon name="send" :size="16" /> 发送
        </button>
      </div>
    </div>

    <!-- 线索册抽屉 -->
    <div v-if="clueOpen" class="script-drawer-mask" @click.self="clueOpen = false">
      <div class="script-drawer">
        <div class="script-drawer-head">
          <h3>线索册 · 记录本</h3>
          <button title="关闭" @click="clueOpen = false"><Icon name="close" :size="16" /></button>
        </div>
        <p class="script-drawer-sub">已记录 {{ (session.clues_found || []).length }} / {{ session.clue_total || 0 }} 条线索；随剧情推进自动更新。</p>
        <div v-if="!(session.clues || []).length" class="script-drawer-empty">还没有拿到线索，试试追问在场的人或查看场景里的物件。</div>
        <div v-for="clue in (session.clues || [])" :key="clue.id" class="script-drawer-clue">
          <div class="script-drawer-clue-head">
            <Icon name="star" :size="13" /> <b>{{ clue.name }}</b>
            <span>阶段 {{ clue.stage_id }}</span>
          </div>
          <p>{{ clue.description }}</p>
        </div>
      </div>
    </div>
  </div>
</template>
