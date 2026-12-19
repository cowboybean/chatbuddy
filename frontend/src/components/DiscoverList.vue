<script setup>
import { useAppStore } from '../stores'
import Icon from './Icon.vue'

/**
 * V1.2 补丁 T1.40：发现页左分栏（对应聊天页的会话列表位置）。
 * 项目为静态入口，选中项由 store.discoverTab 驱动，右分栏同步显示对应占位内容。
 * 样式参考微信 PC「发现」页：图标 + 文字，选中项微信绿实心高亮。
 */
const store = useAppStore()
const items = [
  { id: 'live', label: '直播', icon: 'live', color: '#fa5151' },
  { id: 'script', label: '剧本杀', icon: 'script', color: '#8b5cf6' },
  { id: 'moments', label: '朋友圈', icon: 'moments', color: '#3b82f6' },
]
</script>

<template>
  <div class="wx-list-panel discover-list">
    <div class="discover-list-head"><h2>发现</h2></div>
    <div class="discover-items">
      <button
        v-for="item in items"
        :key="item.id"
        class="discover-item"
        :class="{ active: store.discoverTab === item.id }"
        @click="store.selectDiscoverTab(item.id)"
      >
        <span
          class="discover-item-icon"
          :style="{ color: store.discoverTab === item.id ? '#fff' : item.color }"
        >
          <Icon :name="item.icon" :size="20" />
        </span>
        <span class="discover-item-label">{{ item.label }}</span>
      </button>
    </div>
    <div class="discover-list-foot">直播与剧本杀已开放；朋友圈功能开发中，当前为占位页面</div>
  </div>
</template>
