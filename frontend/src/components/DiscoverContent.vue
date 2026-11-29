<script setup>
import { computed } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'

/**
 * V1.2 补丁 T1.40：发现页右分栏占位内容（直播 / 朋友圈尚未开发）。
 * 默认打开第一个项目「直播」；窄屏提供返回按钮回到左分栏。
 */
const store = useAppStore()
const tabs = {
  live: { title: '直播', icon: 'live', desc: '正在发生的 live 现场' },
  moments: { title: '朋友圈', icon: 'moments', desc: '彼此的近况与分享' },
}
const current = computed(() => tabs[store.discoverTab] || tabs.live)
</script>

<template>
  <div class="wx-form-panel discover-content">
    <div class="discover-head">
      <button class="wx-back" title="返回发现" @click="store.backToList()">
        <Icon name="back" :size="20" />
      </button>
      <h2>{{ current.title }}</h2>
    </div>
    <div class="discover-placeholder">
      <div class="discover-placeholder-icon">
        <Icon :name="current.icon" :size="46" />
      </div>
      <h3>{{ current.title }}</h3>
      <p>功能开发中，敬请期待</p>
      <span>{{ current.desc }} · 当前为占位页面</span>
    </div>
  </div>
</template>
