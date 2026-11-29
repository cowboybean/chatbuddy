import { createRouter, createWebHashHistory } from 'vue-router'
import MainView from '../views/Main.vue'

// base='./' 与 hash 模式组合，保证生产单端口托管 / 局域网访问下资源路径正确
// V1.1：主界面由单页 Home.vue 重构为微信 PC 三栏 Main.vue
const router = createRouter({
  history: createWebHashHistory(),
  routes: [{ path: '/', name: 'main', component: MainView }],
})

export default router
