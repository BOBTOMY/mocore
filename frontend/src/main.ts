import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router from './router'
import './styles.css'

createApp(App).use(createPinia()).use(router).mount('#app')

// PWA：生产构建下注册 Service Worker（缓存前端壳，/api 不缓存）；开发模式不注册，避免热更新被缓存干扰
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {
      /* 不支持或被浏览器策略禁用时静默降级 */
    })
  })
}
