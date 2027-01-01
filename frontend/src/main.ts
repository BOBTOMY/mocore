import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router from './router'
import './styles.css'

createApp(App).use(createPinia()).use(router).mount('#app')

// 桌面壳（Tauri）里禁用 Service Worker：壳随安装包升级，旧 SW 缓存会让人继续跑到旧前端。
// 壳首次打开带 ?desktop=1，同时兼容 Tauri 注入对象；本地记住标记，刷新后仍生效。
const desktopQuery = new URLSearchParams(window.location.search).has('desktop')
const inDesktopShell =
  desktopQuery ||
  Boolean((window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__) ||
  (() => {
    try {
      return window.localStorage.getItem('mocore-desktop') === '1'
    } catch {
      return false
    }
  })()
if (desktopQuery) {
  try {
    window.localStorage.setItem('mocore-desktop', '1')
  } catch {
    /* 存储不可用时忽略 */
  }
}

// PWA：生产构建下注册 Service Worker（缓存前端壳，/api 不缓存）；开发模式与桌面壳不注册
if (import.meta.env.PROD && 'serviceWorker' in navigator && !inDesktopShell) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {
      /* 不支持或被浏览器策略禁用时静默降级 */
    })
  })
}
