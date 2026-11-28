<script setup>
import { RouterView } from 'vue-router'
</script>

<template>
  <div class="app-shell">
    <header class="app-header">
      <h1>chatbuddy</h1>
      <span class="badge">M0 脚手架</span>
    </header>
    <main class="app-main">
      <RouterView />
    </main>
  </div>
</template>
