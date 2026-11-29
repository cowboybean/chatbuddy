<script setup>
import { computed } from 'vue'

/** 本地头像：用名称 hash 生成柔和底色 + emoji，零外链、零联网（隐私定位）。 */
const props = defineProps({
  text: { type: String, default: '🙂' },
  size: { type: [Number, String], default: 40 },
  round: { type: Boolean, default: false },
})

const px = computed(() => `${Number(props.size)}px`)
const fontSize = computed(() => `${Math.max(12, Math.round(Number(props.size) * 0.5))}px`)
const background = computed(() => {
  const value = props.text || 'x'
  let hash = 0
  for (let index = 0; index < value.length; index += 1) {
    hash = (hash * 31 + value.charCodeAt(index)) % 360
  }
  return `hsl(${hash}, 38%, 86%)`
})
</script>

<template>
  <div
    class="wx-avatar"
    :style="{
      width: px, height: px, fontSize, background,
      borderRadius: round ? '50%' : '5px',
    }"
  >{{ text || '🙂' }}</div>
</template>
