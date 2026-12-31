/* 墨核 MoCore — Service Worker
 * 只缓存前端静态壳（index.html / 图标 / 构建产物）；/api 一律直连网络，不缓存书稿与模型数据。
 * 升级前端后改 SW_VERSION 即可清掉旧缓存。
 */
const SW_VERSION = 'mocore-shell-v1'
const SHELL_CACHE = SW_VERSION + '-shell'
const RUNTIME_CACHE = SW_VERSION + '-runtime'
const SHELL_PRECACHE = ['/', '/index.html', '/manifest.webmanifest', '/icons/icon-192.png', '/icons/icon-512.png']

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) => cache.addAll(SHELL_PRECACHE)).then(() => self.skipWaiting())
  )
})

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => !k.startsWith(SW_VERSION)).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  )
})

self.addEventListener('fetch', (event) => {
  const req = event.request
  if (req.method !== 'GET') return
  const url = new URL(req.url)
  if (url.origin !== self.location.origin) return

  // 接口一律走网络（含 SSE 流式生成），不经过缓存
  if (url.pathname.startsWith('/api/')) return

  // 页面导航：网络优先，断网回退缓存里的首页壳
  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req)
        .then((res) => {
          const copy = res.clone()
          caches.open(SHELL_CACHE).then((cache) => cache.put('/index.html', copy)).catch(() => {})
          return res
        })
        .catch(() => caches.match('/index.html').then((hit) => hit || caches.match('/')))
    )
    return
  }

  // 静态资源（/assets/ 与图标、manifest）：缓存优先，运行时回填
  event.respondWith(
    caches.match(req).then((hit) => {
      if (hit) return hit
      return fetch(req).then((res) => {
        if (res && res.ok && (url.pathname.startsWith('/assets/') || url.pathname.startsWith('/icons/') || url.pathname === '/manifest.webmanifest')) {
          const copy = res.clone()
          caches.open(RUNTIME_CACHE).then((cache) => cache.put(req, copy)).catch(() => {})
        }
        return res
      })
    })
  )
})
