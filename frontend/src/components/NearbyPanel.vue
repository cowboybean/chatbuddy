<script setup>
import { computed, onMounted, ref } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'
import Avatar from './Avatar.vue'

/**
 * 右侧内容区 · 附近的人（E 模块 / D3）：随机 3 张预置伴侣卡片，可一键添加。
 * V1.2 补丁（T1.37）：已添加进通讯录的卡片按钮改为「去聊天」，点击打开该伴侣会话。
 */
const store = useAppStore()
const busy = ref(false)

// preset_id → profile_id：已添加的预置伴侣（会话与伴侣一对一，profile_id 即会话归属）
const addedMap = computed(() =>
  Object.fromEntries(
    store.profiles.filter((p) => p.preset_id).map((p) => [p.preset_id, p.id]),
  ),
)

function addedProfileId(presetId) {
  return addedMap.value[presetId] || ''
}

function presetName(id) {
  return store.presets.find((item) => item.id === id)?.name || id
}

async function refresh() {
  busy.value = true
  try { await store.loadNearby(3) } finally { busy.value = false }
}

async function add(item) {
  if (busy.value) return
  busy.value = true
  try {
    await store.addFromPreset(item.id)
    // addFromPreset 内部已刷新 profiles，addedMap 响应式更新，按钮自动变为「去聊天」
  } catch (err) {
    store.showNotice(err.message || '添加失败')
  } finally {
    busy.value = false
  }
}

async function goChat(item) {
  const profileId = addedProfileId(item.id)
  if (!profileId) { store.showNotice('伴侣信息尚未同步，请稍后重试'); return }
  if (store.busy) { store.showNotice('请等待当前回复完成'); return }
  try {
    // newSession 对同一伴侣幂等：已有会话直接打开，没有则创建，并切到聊天视图
    const result = await store.newSession(profileId)
    if (!result) return // 未保存离开守卫 / 忙碌，newSession 已给出提示
    store.showNotice(result.reused ? `已打开「${item.name}」的会话` : `已和「${item.name}」开始聊天`)
  } catch (err) {
    store.showNotice(err.message || '打开会话失败')
  }
}

function goContacts() { store.switchNav('contacts'); store.contentRoute = 'empty' }

onMounted(refresh)
</script>

<template>
  <div class="wx-form-panel">
    <header class="wx-panel-head">
      <button class="wx-back" title="返回" @click="goContacts"><Icon name="back" :size="20" /></button>
      <h2>附近的人</h2>
      <div class="head-spacer"></div>
      <button class="head-text-btn" title="换一批" :disabled="busy" @click="refresh">
        <Icon name="refresh" :size="18" />
      </button>
    </header>

    <div class="wx-form-scroll nearby-scroll">
      <div class="nearby-intro">
        <span class="intro-icon green"><Icon name="users" :size="22" /></span>
        <div>
          <h3>认识几位新朋友</h3>
          <p>每次从系统预置伴侣库随机推荐 3 位，同批不重复，纯本地随机、不联网。</p>
        </div>
      </div>

      <div class="nearby-cards">
        <article v-for="item in store.nearby" :key="item.id" class="nearby-card">
          <div class="nearby-card-head">
            <Avatar :text="item.avatar" :size="54" />
            <div class="nearby-name">
              <h4>{{ item.name }}</h4>
              <span class="tag-soft">{{ presetName(item.personality_id) }}</span>
              <span v-if="item.gender && item.gender !== '保密'" class="tag-soft">{{ item.gender }}</span>
            </div>
            <span class="nearby-affinity"><Icon name="heart" :size="13" /> {{ item.affinity }}</span>
          </div>
          <p class="nearby-tagline">{{ item.tagline }}</p>
          <p class="nearby-bio">{{ item.bio }}</p>
          <div class="nearby-tags">
            <span v-for="tag in item.relations" :key="tag" class="chip static">{{ tag }}</span>
          </div>
          <p class="nearby-impression">「{{ item.impression || '还没有留下印象' }}」</p>
          <button
            class="btn-primary full"
            :class="{ 'btn-chat': addedProfileId(item.id) }"
            :disabled="busy"
            @click="addedProfileId(item.id) ? goChat(item) : add(item)"
          >
            <Icon v-if="addedProfileId(item.id)" name="chat" :size="15" />
            {{ addedProfileId(item.id) ? '去聊天' : '添加为伴侣' }}
          </button>
        </article>
      </div>

      <div v-if="!store.nearby.length && !busy" class="wx-list-empty">
        <p>暂时没有可推荐的人</p><span>点击右上角刷新试试</span>
      </div>

      <p class="nearby-foot">
        <Icon name="info" :size="13" /> 预置库为只读种子数据；添加后按钮变为「去聊天」可直接打开会话，档案可在通讯录里编辑。
      </p>
    </div>
  </div>
</template>
