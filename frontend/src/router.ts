import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from './stores/auth'
import SetupView from './views/SetupView.vue'
import LoginView from './views/LoginView.vue'
import ShelfView from './views/ShelfView.vue'
import WorkspaceView from './views/WorkspaceView.vue'
import ChapterView from './views/ChapterView.vue'
import LedgerView from './views/LedgerView.vue'
import ModelsView from './views/ModelsView.vue'
import RulesView from './views/RulesView.vue'
import SnapshotsView from './views/SnapshotsView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/setup', name: 'setup', component: SetupView },
    { path: '/login', name: 'login', component: LoginView },
    { path: '/', name: 'shelf', component: ShelfView },
    { path: '/projects/:id/workspace', name: 'workspace', component: WorkspaceView },
    { path: '/projects/:id/chapters/:no', name: 'chapter', component: ChapterView },
    { path: '/projects/:id/ledger', name: 'ledger', component: LedgerView },
    { path: '/projects/:id/snapshots', name: 'snapshots', component: SnapshotsView },
    { path: '/settings/models', name: 'models', component: ModelsView },
    { path: '/settings/rules', name: 'rules', component: RulesView },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
  scrollBehavior() {
    return { top: 0 }
  },
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  if (!auth.ready) await auth.refresh()

  if (auth.offline) {
    // 离线：只展示缓存的页面壳，停在登录页并提示恢复连接
    return to.name === 'login' ? true : { name: 'login' }
  }
  if (!auth.initialized) {
    return to.name === 'setup' ? true : { name: 'setup' }
  }
  if (to.name === 'setup') {
    return auth.user ? { name: 'shelf' } : { name: 'login' }
  }
  if (!auth.user) {
    return to.name === 'login' ? true : { name: 'login' }
  }
  if (to.name === 'login') return { name: 'shelf' }
  return true
})

export default router
