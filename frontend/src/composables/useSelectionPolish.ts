import { computed, onBeforeUnmount, onMounted, reactive, ref, type Ref } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import type { PolishPendingEdit } from '../api'

/**
 * 局部打磨的共享状态与交互：
 * - 监听正文选区 → 记录文字与浮动工具条位置（桌面跟随选区，手机贴底）
 * - 面板开关与当前锁定的选区（polish）
 * - 「修改清单」按产物分开保存（切环节 / 切章不丢，回到原产物还能接着应用）
 * - 离开页面前若有未应用的清单 → 浏览器确认
 */

export type PolishTab = 'discuss' | 'rewrite' | 'list'

export interface SelectionToolbarPos {
  top: number
  left: number
  below: boolean
  mobile: boolean
}

export interface UseSelectionPolishOptions {
  contentWrap: Ref<HTMLElement | null>
  /** 修改清单按产物隔离保存的键（例如 stage id / 章节号:stage） */
  pendingKey: () => string
  /** 面板打开时回调（例如暂停朗读） */
  onPanelOpen?: () => void
}

export function useSelectionPolish(options: UseSelectionPolishOptions) {
  const selText = ref('')
  const selPos = ref<SelectionToolbarPos | null>(null)
  const polish = reactive<{ open: boolean; mode: PolishTab; text: string; seq: number }>({
    open: false,
    mode: 'discuss',
    text: '',
    seq: 0,
  })

  const pendingByKey = reactive<Record<string, PolishPendingEdit[]>>({})
  const pending = computed<PolishPendingEdit[]>({
    get: () => pendingByKey[options.pendingKey()] ?? [],
    set: (list) => {
      pendingByKey[options.pendingKey()] = list
    },
  })
  const pendingCount = computed(() => pending.value.length)
  const totalPending = computed(() => Object.values(pendingByKey).reduce((n, list) => n + (list?.length ?? 0), 0))

  let pressing = false
  let pressTimer: number | undefined
  let raf = 0

  function setSelectionEmpty() {
    selText.value = ''
    selPos.value = null
  }

  /**
   * 工具条定位：始终贴着选区浮出（桌面与手机一致）。
   * - 选区跨多行 / 跨屏时，取「视口内最后一个可见行」当锚点（即手指 / 鼠标停下的位置），
   *   长段选中也不用滚到整段末尾才看到按钮
   * - 桌面默认浮在选区上方、顶部放不下翻到下方；手机默认浮在选区下方（避开系统自带的「拷贝 / 粘贴」菜单），
   *   底部放不下翻到上方
   */
  function positionToolbar() {
    const el = options.contentWrap.value
    if (!el) return
    const sel = window.getSelection()
    if (!sel || sel.isCollapsed || !sel.rangeCount) return
    const range = sel.getRangeAt(0)
    if (!el.contains(range.commonAncestorContainer)) return
    const vw = window.innerWidth
    const vh = window.innerHeight
    const mobile = window.matchMedia('(max-width: 1023px)').matches
    const rects = Array.from(range.getClientRects()).filter((r) => r.width > 1 && r.height > 1)
    let anchor: DOMRect | null = null
    for (let i = rects.length - 1; i >= 0; i--) {
      const r = rects[i]
      if (r.bottom > 60 && r.top < vh - 8) {
        anchor = r
        break
      }
    }
    if (!anchor) anchor = range.getBoundingClientRect()
    if (!anchor || (!anchor.width && !anchor.height)) return
    const half = Math.min(150, vw / 2 - 8)
    const left = Math.max(half + 8, Math.min(anchor.left + anchor.width / 2, vw - half - 8))
    const topLimit = mobile ? 62 : 72
    const barRoom = 52
    const fitsBelow = anchor.bottom + barRoom <= vh - 8
    const below = mobile ? fitsBelow : anchor.top < topLimit + 18
    const top = below ? Math.min(anchor.bottom + 10, vh - barRoom) : Math.max(anchor.top - 10, topLimit + 32)
    selPos.value = { mobile, left, below, top }
  }

  function onSelectionChange() {
    if (pressing) return
    const el = options.contentWrap.value
    if (!el) {
      if (selText.value) setSelectionEmpty()
      return
    }
    const sel = window.getSelection()
    if (!sel || sel.isCollapsed || !sel.rangeCount) {
      setSelectionEmpty()
      return
    }
    const range = sel.getRangeAt(0)
    if (!el.contains(range.commonAncestorContainer)) {
      setSelectionEmpty()
      return
    }
    const text = sel.toString().trim()
    if (text.length < 2) {
      setSelectionEmpty()
      return
    }
    selText.value = text
    positionToolbar()
  }

  function onScroll() {
    if (!selText.value) return
    cancelAnimationFrame(raf)
    raf = requestAnimationFrame(positionToolbar)
  }

  /** 工具条按下 / 抬起：保住已捕获的选区，避免点按钮时被浏览器先清掉选区 */
  function beginToolbarPress() {
    pressing = true
    if (pressTimer) window.clearTimeout(pressTimer)
  }
  function endToolbarPress() {
    if (pressTimer) window.clearTimeout(pressTimer)
    pressTimer = window.setTimeout(() => {
      pressing = false
    }, 80)
  }

  function clearSel() {
    setSelectionEmpty()
    pressing = false
    window.getSelection()?.removeAllRanges()
  }

  /** 锁定选区并打开面板；返回 true 表示面板原本就开着、且切换到了另一段选区 */
  function openPolish(mode: 'discuss' | 'rewrite'): boolean {
    const text = selText.value
    if (!text) return false
    const changed = polish.open && !!polish.text && polish.text !== text
    polish.text = text
    polish.mode = mode
    polish.seq += 1
    polish.open = true
    pressing = false
    setSelectionEmpty()
    window.getSelection()?.removeAllRanges()
    options.onPanelOpen?.()
    return changed
  }

  /** 产物卡头「✎ 局部打磨」按钮：切换停靠面板（没有选区时打开到清单或讨论） */
  function togglePolishPanel() {
    if (polish.open) {
      polish.open = false
      polish.text = ''
      return
    }
    polish.text = ''
    polish.mode = pendingCount.value ? 'list' : 'discuss'
    polish.seq += 1
    polish.open = true
    setSelectionEmpty()
    options.onPanelOpen?.()
  }

  function closePolish() {
    polish.open = false
    polish.text = ''
    selPos.value = null
  }

  /** 采用改写加入清单后：清掉当前选区（面板会自己切到「清单」页签） */
  function clearAfterAdopt() {
    setSelectionEmpty()
    polish.text = ''
    window.getSelection()?.removeAllRanges()
  }

  function beforeUnloadGuard(e: BeforeUnloadEvent) {
    if (totalPending.value > 0) {
      e.preventDefault()
      e.returnValue = ''
    }
  }

  onMounted(() => {
    document.addEventListener('selectionchange', onSelectionChange)
    window.addEventListener('scroll', onScroll, true)
    window.addEventListener('resize', onScroll)
    window.addEventListener('beforeunload', beforeUnloadGuard)
  })
  onBeforeUnmount(() => {
    document.removeEventListener('selectionchange', onSelectionChange)
    window.removeEventListener('scroll', onScroll, true)
    window.removeEventListener('resize', onScroll)
    window.removeEventListener('beforeunload', beforeUnloadGuard)
    cancelAnimationFrame(raf)
    if (pressTimer) window.clearTimeout(pressTimer)
  })
  onBeforeRouteLeave(() => {
    if (totalPending.value <= 0) return true
    return window.confirm(`修改清单里还有 ${totalPending.value} 处修改没有应用，离开后会丢失，确定离开吗？`)
  })

  return {
    selText,
    selPos,
    polish,
    pending,
    pendingCount,
    totalPending,
    clearSel,
    openPolish,
    togglePolishPanel,
    closePolish,
    clearAfterAdopt,
    beginToolbarPress,
    endToolbarPress,
  }
}
