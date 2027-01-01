import { defineStore } from 'pinia'
import { api, type SetupStatus, type User } from '../api'

export const useAuthStore = defineStore('auth', {
  state: () => ({
    user: null as User | null,
    initialized: null as boolean | null,
    ready: false,
    /** 桌面单机模式（Tauri 壳）：免登录，本机用户即管理员 */
    desktop: false,
    /** 连不上后端（断网 / 服务未启动）：PWA 壳可离线打开，但登录与书稿必须先恢复连接 */
    offline: false,
  }),
  actions: {
    async refresh() {
      try {
        const status = await api<SetupStatus>('/setup/status')
        this.initialized = status.initialized
        this.desktop = Boolean(status.desktop)
        if (status.initialized) {
          try {
            this.user = await api<User>('/auth/me')
          } catch {
            this.user = null
          }
        } else {
          this.user = null
        }
        this.offline = false
      } catch {
        this.offline = true
      } finally {
        this.ready = true
      }
    },
    async login(username: string, password: string) {
      this.user = await api<User>('/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username, password }),
      })
    },
    async setup(payload: { username: string; password: string; books_dir?: string }) {
      this.user = await api<User>('/auth/setup', {
        method: 'POST',
        body: JSON.stringify(payload),
      })
      this.initialized = true
    },
    async logout() {
      if (this.desktop) return
      await api('/auth/logout', { method: 'POST' })
      this.user = null
    },
  },
})
