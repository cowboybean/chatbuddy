import { createRouter, createWebHashHistory } from 'vue-router'
import HomeView from '../views/Home.vue'

// base='./' 与 hash 模式组合，保证生产单端口托管 / 局域网访问下资源路径正确
const router = createRouter({
  history: createWebHashHistory(),
  routes: [{ path: '/', name: 'home', component: HomeView }],
})

export default router
