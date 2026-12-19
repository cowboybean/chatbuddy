<script setup>
import { computed } from 'vue'
import { useAppStore } from '../stores'
import Icon from './Icon.vue'
import LiveRoomList from './LiveRoomList.vue'
import LiveRoomDetail from './LiveRoomDetail.vue'
import LiveRoomSettings from './LiveRoomSettings.vue'
import ScriptList from './ScriptList.vue'
import ScriptDetail from './ScriptDetail.vue'
import ScriptEditor from './ScriptEditor.vue'

/**
 * 发现页右分栏。
 * - 直播：liveView='list' 推荐 9 个直播间，'room' 对话页，'settings' 独立设置页；
 * - 剧本杀（V1.7）：scriptView='list' 剧本列表，'play' 游玩页，'editor' 创作页；
 * - 朋友圈：仍为占位（本版不开发）。
 * 退出重进弹层：直播与剧本杀各自独立，互不干扰。
 */
const store = useAppStore()
const tabs = {
  live: { title: '直播', icon: 'live', desc: '正在发生的 live 现场' },
  script: { title: '剧本杀', icon: 'script', desc: '一场由你决定走向的故事' },
  moments: { title: '朋友圈', icon: 'moments', desc: '彼此的近况与分享' },
}
const current = computed(() => tabs[store.discoverTab] || tabs.live)
const isLive = computed(() => store.discoverTab === 'live')
const isScript = computed(() => store.discoverTab === 'script')
</script>

<template>
  <div class="wx-form-panel discover-content">
    <!-- 直播：列表 / 直播间 / 设置页三选一 -->
    <template v-if="isLive">
      <LiveRoomSettings v-if="store.liveView === 'settings'" />
      <LiveRoomDetail v-else-if="store.liveView === 'room'" />
      <template v-else>
        <div class="discover-head">
          <button class="wx-back" title="返回发现" @click="store.backToList()">
            <Icon name="back" :size="20" />
          </button>
          <h2>{{ current.title }}</h2>
        </div>
        <div class="discover-live-scroll"><LiveRoomList /></div>
      </template>
    </template>

    <!-- V1.7 剧本杀：列表 / 游玩 / 创作三选一 -->
    <template v-else-if="isScript">
      <ScriptEditor v-if="store.scriptView === 'editor'" />
      <ScriptDetail v-else-if="store.scriptView === 'play'" />
      <template v-else>
        <div class="discover-head">
          <button class="wx-back" title="返回发现" @click="store.backToList()">
            <Icon name="back" :size="20" />
          </button>
          <h2>{{ current.title }}</h2>
        </div>
        <div class="discover-script-scroll"><ScriptList /></div>
      </template>
    </template>

    <!-- 朋友圈：占位 -->
    <template v-else>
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
    </template>

    <!-- 直播退出重进：新开 / 续播 选择弹层 -->
    <div v-if="store.liveChoiceOpen" class="live-modal-mask" @click.self="store.liveChoiceOpen = false">
      <div class="live-modal">
        <h3>重新进入「{{ store.liveRoom?.name }}」</h3>
        <p>检测到上一次直播还有聊天内容，你想怎么继续？</p>
        <button class="live-modal-opt primary" @click="store.enterLiveRoom(store.liveRoom?.id, 'new')">
          <b>开始新的直播</b>
          <span>清除之前的聊天内容，重新开场</span>
        </button>
        <button class="live-modal-opt" @click="store.enterLiveRoom(store.liveRoom?.id, 'resume')">
          <b>接上一次直播</b>
          <span>保留聊天内容，接着和主播互动</span>
        </button>
        <button class="live-modal-cancel" @click="store.liveChoiceOpen = false">取消</button>
      </div>
    </div>

    <!-- V1.7 剧本杀退出重进：新开 / 续玩 选择弹层 -->
    <div v-if="store.scriptChoiceOpen && !store.scriptEntering" class="live-modal-mask" @click.self="store.scriptChoiceOpen = false">
      <div class="live-modal">
        <h3>重新进入「{{ store.scriptDetail?.title || '剧本' }}」</h3>
        <p>检测到上一次的游玩记录，你想怎么继续？</p>
        <button class="live-modal-opt primary" :disabled="store.scriptEntering" @click="store.enterScript(store.scriptPendingId, 'new')">
          <b>重新开始</b>
          <span>清空之前的游玩记录，从开场旁白重新开始</span>
        </button>
        <button class="live-modal-opt" :disabled="store.scriptEntering" @click="store.enterScript(store.scriptPendingId, 'resume')">
          <b>接着上次玩</b>
          <span>保留阶段、线索册与全部对话，继续这一局</span>
        </button>
        <button class="live-modal-cancel" @click="store.scriptChoiceOpen = false">取消</button>
      </div>
    </div>

    <!-- 进入剧本（新开 / 续玩 / 重新开始）加载进度：遮罩挡住重复点击，避免重复发请求 -->
    <div v-if="store.scriptEntering" class="script-enter-mask">
      <div class="script-enter-card" role="status" aria-live="polite">
        <div class="script-enter-icon"><Icon name="script" :size="26" /></div>
        <h3>正在载入剧本</h3>
        <p class="script-enter-stage">{{ store.scriptEnterStage || '正在准备剧本…' }}</p>
        <div class="script-enter-track">
          <div class="script-enter-bar" :style="{ width: store.scriptEnterProgress + '%' }"></div>
        </div>
        <div class="script-enter-foot">
          <b>{{ store.scriptEnterProgress }}%</b>
          <span>加载期间请勿重复点击，稍候即可</span>
        </div>
      </div>
    </div>
  </div>
</template>
