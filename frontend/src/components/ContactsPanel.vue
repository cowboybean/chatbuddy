<script setup>
import { computed, ref } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'
import Avatar from './Avatar.vue'

/** 中间栏 · 微信式通讯录（C 模块）：新的朋友 / 附近的人 / 联系人 + 原生分组只读占位。 */
const store = useAppStore()
const nativeOpen = ref(false)

const filtered = computed(() => {
  const keyword = (store.searchQuery || '').trim().toLowerCase()
  const list = store.profiles || []
  if (!keyword) return list
  return list.filter((item) =>
    [item.name, item.alias, item.tagline].some((value) =>
      (value || '').toLowerCase().includes(keyword),
    ),
  )
})

// T1.39：好友列表直接发消息。若该伴侣的会话此前被隐藏，newSession 会自动取消隐藏并恢复列表
async function startChat(profileId) {
  if (store.busy) { store.showNotice('请等待当前回复完成'); return }
  try {
    const result = await store.newSession(profileId)
    if (!result) return
    store.showNotice(result.reused ? '已打开 TA 的现有会话' : '已发起新会话')
  } catch (err) {
    store.showNotice(err.message || '发起会话失败')
  }
}
</script>

<template>
  <div class="wx-list-panel">
    <div class="wx-list-head">
      <div class="wx-search">
        <Icon name="search" :size="15" />
        <input v-model="store.searchQuery" type="text" placeholder="搜索伴侣" spellcheck="false" />
        <button v-if="store.searchQuery" class="search-clear" title="清除" @click="store.searchQuery = ''">
          <Icon name="close" :size="13" />
        </button>
      </div>
      <button class="wx-plus" title="添加伴侣" @click="store.openAdd()">
        <Icon name="plus" :size="17" />
      </button>
    </div>

    <div class="wx-list-scroll contacts-scroll">
      <!-- 功能入口 -->
      <div class="contact-group">
        <button class="contact-entry" @click="store.openAdd()">
          <span class="entry-icon orange"><Icon name="plus" :size="19" /></span>
          <span class="entry-text"><b>新的朋友 / 添加伴侣</b><small>手动创建一位伴侣档案</small></span>
          <Icon name="back" :size="14" class="entry-arrow" />
        </button>
        <button class="contact-entry" @click="store.openNearby()">
          <span class="entry-icon green"><Icon name="users" :size="19" /></span>
          <span class="entry-text"><b>附近的人</b><small>从预置库随机认识 3 位新朋友</small></span>
          <Icon name="back" :size="14" class="entry-arrow" />
        </button>
      </div>

      <!-- 联系人 -->
      <div class="contact-section-title">
        联系人 <span class="count">{{ store.profiles.length }}</span>
      </div>
      <div
        v-for="profile in filtered" :key="profile.id"
        class="contact-person"
        :class="{ active: profile.id === store.selectedProfileId && store.contentRoute === 'profile' }"
        role="button" tabindex="0"
        @click="store.openProfile(profile.id)"
        @keydown.enter.self="store.openProfile(profile.id)"
      >
        <Avatar :text="profile.avatar" :size="38" />
        <span class="person-text">
          <b>{{ profile.alias || profile.name }}</b>
          <small>{{ profile.tagline || '还没有一句话设定' }}</small>
        </span>
        <span v-if="profile.is_default" class="tag-default">默认</span>
        <button class="contact-chat" title="发消息" @click.stop="startChat(profile.id)">
          <Icon name="chat" :size="16" />
        </button>
      </div>
      <div v-if="!filtered.length" class="wx-list-empty">
        <p>{{ store.searchQuery ? '没有匹配的伴侣' : '还没有伴侣' }}</p>
        <span v-if="!store.searchQuery">点击右上角 + 添加第一位伴侣</span>
      </div>

      <!-- 微信原生分组：只读占位 -->
      <button class="native-toggle" @click="nativeOpen = !nativeOpen">
        <Icon name="back" :size="13" :class="{ rotated: nativeOpen }" />
        微信原生分组（只读占位）
      </button>
      <div v-if="nativeOpen" class="native-group">
        <div v-for="label in ['群聊', '公众号 / 服务号', '企业微信联系人', '我的企业']" :key="label" class="native-row">
          <span class="native-icon"><Icon name="folder" :size="16" /></span>
          <span>{{ label }}</span>
          <span class="native-tag">暂不开放</span>
        </div>
      </div>
    </div>

    <div class="wx-list-foot">
      <Icon name="info" :size="13" /> 全部伴侣档案仅保存在本机
    </div>
  </div>
</template>
