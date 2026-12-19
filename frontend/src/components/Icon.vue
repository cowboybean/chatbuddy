<script setup>
/** 微信 PC 风格线性图标集合（纯内联 SVG，不依赖外部资源，保持全本地）。 */
const props = defineProps({
  name: { type: String, required: true },
  size: { type: [Number, String], default: 20 },
})
</script>

<template>
  <svg
    :width="size" :height="size" viewBox="0 0 24 24"
    fill="none" stroke="currentColor" stroke-width="1.7"
    stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
  >
    <template v-if="name === 'chat'">
      <path d="M20.5 11.4a8 8 0 0 1-8 8 8.7 8.7 0 0 1-3.4-.7L4 20.5l1.8-4.6A8 8 0 1 1 20.5 11.4Z" />
      <path d="M8.6 11h.01M12.3 11h.01M16 11h.01" stroke-width="2.4" />
    </template>
    <template v-else-if="name === 'contacts'">
      <circle cx="12" cy="8" r="3.4" />
      <path d="M5 20c0-3.4 3-5.6 7-5.6s7 2.2 7 5.6" />
    </template>
    <template v-else-if="name === 'settings'">
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1-2 3.4-.1-.1a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5v.2h-4v-.2a1.6 1.6 0 0 0-1-1.5 1.6 1.6 0 0 0-1.8.3l-.1.1-2-3.4.1-.1a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H4.6v-4h.2a1.6 1.6 0 0 0 1.5-1 1.6 1.6 0 0 0-.3-1.8l-.1-.1 2-3.4.1.1a1.6 1.6 0 0 0 1.8.3 1.6 1.6 0 0 0 1-1.5V3.4h4v.2a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1 2 3.4-.1.1a1.6 1.6 0 0 0-.3 1.8 1.6 1.6 0 0 0 1.5 1h.2v4h-.2a1.6 1.6 0 0 0-1.5 1Z" />
    </template>
    <template v-else-if="name === 'more'">
      <circle cx="5" cy="12" r="1.4" fill="currentColor" stroke="none" />
      <circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none" />
      <circle cx="19" cy="12" r="1.4" fill="currentColor" stroke="none" />
    </template>
    <template v-else-if="name === 'plus'">
      <path d="M12 5v14M5 12h14" />
    </template>
    <template v-else-if="name === 'search'">
      <circle cx="11" cy="11" r="6.5" /><path d="m16 16 4.5 4.5" />
    </template>
    <template v-else-if="name === 'back'">
      <path d="m14.5 5-7 7 7 7" />
    </template>
    <template v-else-if="name === 'close'">
      <path d="M6 6l12 12M18 6 6 18" />
    </template>
    <template v-else-if="name === 'emoji'">
      <circle cx="12" cy="12" r="8.5" /><path d="M8.5 14.2a4.3 4.3 0 0 0 7 0" />
      <path d="M9 9.5h.01M15 9.5h.01" stroke-width="2.4" />
    </template>
    <template v-else-if="name === 'file'">
      <path d="M20 11.5 12.5 19a4.6 4.6 0 0 1-6.5-6.5l7.8-7.8a3.1 3.1 0 0 1 4.4 4.4l-7.8 7.8a1.6 1.6 0 0 1-2.2-2.2l7-7" />
    </template>
    <template v-else-if="name === 'scissors'">
      <circle cx="6" cy="7" r="2.4" /><circle cx="6" cy="17" r="2.4" />
      <path d="M8.2 8.6 20 19M8.2 15.4 20 5" />
    </template>
    <template v-else-if="name === 'mic'">
      <rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" />
    </template>
    <template v-else-if="name === 'send'">
      <path d="M4 12 20 4l-4 16-4.5-6.5L4 12Z" /><path d="m11.5 13.5 4-7" />
    </template>
    <template v-else-if="name === 'edit'">
      <path d="M4 20h4L19 9a2.1 2.1 0 0 0-3-3L5 17v3Z" /><path d="M14.5 7.5 17 10" />
    </template>
    <template v-else-if="name === 'trash'">
      <path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5" />
    </template>
    <template v-else-if="name === 'refresh'">
      <path d="M20 11a8 8 0 0 0-14-4.5L4 9M4 4v5h5M4 13a8 8 0 0 0 14 4.5L20 15M20 20v-5h-5" />
    </template>
    <template v-else-if="name === 'check'">
      <path d="m5 12.5 4.5 4.5L19 7" />
    </template>
    <template v-else-if="name === 'heart'">
      <path d="M12 20s-7.5-4.6-7.5-9.4A4.1 4.1 0 0 1 12 7.8a4.1 4.1 0 0 1 7.5 2.8C19.5 15.4 12 20 12 20Z" />
    </template>
    <template v-else-if="name === 'users'">
      <circle cx="9" cy="8" r="3" /><path d="M3.5 19c0-3 2.4-5 5.5-5s5.5 2 5.5 5" />
      <path d="M16 5.5a3 3 0 0 1 0 5.8M17 14.4c2.2.5 3.5 2.2 3.5 4.6" />
    </template>
    <template v-else-if="name === 'star'">
      <path d="m12 3.5 2.7 5.5 6 .9-4.3 4.2 1 6-5.4-2.8-5.4 2.8 1-6L3.3 9.9l6-.9L12 3.5Z" />
    </template>
    <template v-else-if="name === 'info'">
      <circle cx="12" cy="12" r="8.5" /><path d="M12 11v5M12 8h.01" />
    </template>
    <template v-else-if="name === 'at'">
      <circle cx="12" cy="12" r="3.5" /><path d="M15.5 12v1.8a2.6 2.6 0 0 0 5 0V12a8.5 8.5 0 1 0-3.4 6.8" />
    </template>
    <template v-else-if="name === 'sparkle'">
      <path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3Z" />
      <path d="M18.5 16.5l.7 2 2 .7-2 .7-.7 2-.7-2-2-.7 2-.7.7-2Z" />
    </template>
    <template v-else-if="name === 'folder'">
      <path d="M3.5 7.5h6l2 2h9v9a1.5 1.5 0 0 1-1.5 1.5h-14A1.5 1.5 0 0 1 3.5 18.5v-11Z" />
    </template>
    <template v-else-if="name === 'eye-off'">
      <path d="M3 3l18 18" />
      <path d="M10.6 6.2A9.8 9.8 0 0 1 12 6c5 0 9 4.5 9 6 0 .8-1.1 2.3-2.8 3.6M6.3 7.7C4.3 9 3 10.8 3 12c0 1.5 4 6 9 6 1.3 0 2.5-.3 3.6-.8" />
      <path d="M9.8 10.1a3 3 0 0 0 4.1 4.1" />
    </template>
    <!-- T1.40：发现页图标（指南针 / 直播 / 朋友圈） -->
    <template v-else-if="name === 'discover'">
      <circle cx="12" cy="12" r="9" />
      <path d="m15.3 8.7-1.9 4.7-4.7 1.9 1.9-4.7 4.7-1.9Z" />
    </template>
    <template v-else-if="name === 'live'">
      <rect x="3" y="5.5" width="13" height="13" rx="3" />
      <path d="m16 10 5-3v10l-5-3" />
    </template>
    <template v-else-if="name === 'upload'">
      <path d="M12 16V4M7.5 8.5 12 4l4.5 4.5" />
      <path d="M4.5 15v3.5A1.5 1.5 0 0 0 6 20h12a1.5 1.5 0 0 0 1.5-1.5V15" />
    </template>
    <template v-else-if="name === 'download'">
      <path d="M12 4v12M7.5 11.5 12 16l4.5-4.5" />
      <path d="M4.5 15v3.5A1.5 1.5 0 0 0 6 20h12a1.5 1.5 0 0 0 1.5-1.5V15" />
    </template>
    <template v-else-if="name === 'moments'">
      <circle cx="12" cy="12" r="8.5" />
      <circle cx="12" cy="12" r="2.9" />
      <path d="M12 3.5v5.6M12 14.9v5.6M3.5 12h5.6M14.9 12h5.6" />
    </template>
    <!-- T1.76：发现页剧本杀入口（剧本册 + 面具星标） -->
    <template v-else-if="name === 'script'">
      <path d="M6 3.5h9a3 3 0 0 1 3 3v13a3 3 0 0 1-3 3H6a2 2 0 0 1-2-2v-15a2 2 0 0 1 2-2Z" />
      <path d="M8 8h7M8 12h7M8 16h4" />
      <path d="m16.5 9 .6 1.6 1.6.6-1.6.6-.6 1.6-.6-1.6-1.6-.6 1.6-.6.6-1.6Z" fill="currentColor" stroke="none" />
    </template>
    <template v-else>
      <circle cx="12" cy="12" r="8.5" />
    </template>
  </svg>
</template>
