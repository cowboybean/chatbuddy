<script setup>
/** 微信式空态：双气泡图标 + 主标题 + 说明。 */
defineProps({
  title: { type: String, default: '选择一个会话开始聊天' },
  hint: { type: String, default: '所有对话与伴侣档案仅保存在本机，不会上传到云端' },
})
</script>

<template>
  <div class="wx-empty">
    <svg width="104" height="104" viewBox="0 0 104 104" fill="none" aria-hidden="true">
      <rect x="10" y="20" width="58" height="42" rx="10" fill="#e3e6e9" />
      <path d="M26 62l-2 11 13-11" fill="#e3e6e9" />
      <circle cx="29" cy="41" r="3.4" fill="#b9bec4" />
      <circle cx="39" cy="41" r="3.4" fill="#b9bec4" />
      <circle cx="49" cy="41" r="3.4" fill="#b9bec4" />
      <rect x="38" y="48" width="56" height="40" rx="10" fill="#cdd3d8" />
      <path d="M82 88l2 11-13-11" fill="#cdd3d8" />
      <path d="M54 68h24M54 76h16" stroke="#aeb5bb" stroke-width="3" stroke-linecap="round" />
    </svg>
    <h2>{{ title }}</h2>
    <p>{{ hint }}</p>
  </div>
</template>
