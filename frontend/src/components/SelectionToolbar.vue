<script setup lang="ts">
import { computed } from 'vue'
import type { SelectionToolbarPos } from '../composables/useSelectionPolish'

/**
 * 选区工具条：正文里选中 ≥2 字后浮出，贴着选区（桌面 / 手机同一套定位）。
 * - 桌面：默认在选区上方，顶部放不下翻到下方
 * - 手机：默认在选区下方（避开系统自带的选区菜单），底部放不下翻到上方
 * 跨多行 / 跨屏的长选区以视口内最后一个可见行为锚点，不需要滚到整段末尾。
 */
const props = defineProps<{ text: string; pos: SelectionToolbarPos }>()
const emit = defineEmits<{
  (e: 'press'): void
  (e: 'release'): void
  (e: 'direct'): void
  (e: 'discuss'): void
  (e: 'rewrite'): void
  (e: 'clear'): void
}>()

const count = computed(() => props.text.replace(/\s+/g, '').length)
const style = computed(() => ({ top: `${props.pos.top}px`, left: `${props.pos.left}px` }))
const modeClass = computed(() => (props.pos.mobile ? ['mobile', props.pos.below ? 'below' : 'above'] : props.pos.below ? 'below' : 'above'))
</script>

<template>
  <Teleport to="body">
    <div
      class="sel-float"
      :class="modeClass"
      :style="style"
      role="toolbar"
      aria-label="局部打磨工具条"
      @pointerdown="emit('press')"
      @pointerup="emit('release')"
      @pointercancel="emit('release')"
      @mousedown.prevent
    >
      <span class="sel-float-count" :title="text.slice(0, 80)">已选 {{ count }} 字</span>
      <button type="button" class="sel-float-btn primary" @click.stop="emit('direct')">✎ 直接改</button>
      <button type="button" class="sel-float-btn" @click.stop="emit('discuss')">💬 讨论</button>
      <button type="button" class="sel-float-btn" @click.stop="emit('rewrite')">✏️ 改写</button>
      <button type="button" class="sel-float-x" title="取消选择" aria-label="取消选择" @click.stop="emit('clear')">✕</button>
    </div>
  </Teleport>
</template>

<style scoped>
.sel-float {
  position: fixed;
  z-index: 80;
  display: inline-flex;
  align-items: center;
  gap: 2px;
  max-width: calc(100vw - 16px);
  padding: 5px 6px 5px 10px;
  background: var(--ink);
  color: #f6efe0;
  border-radius: 10px;
  box-shadow: 0 8px 24px rgba(31, 29, 26, 0.3);
  font-size: 12.5px;
  line-height: 1.2;
  white-space: nowrap;
  animation: sel-pop 0.12s ease-out;
}
.sel-float.above {
  transform: translate(-50%, -100%);
}
.sel-float.below {
  transform: translate(-50%, 0);
}
.sel-float.mobile {
  padding: 6px 6px 6px 12px;
  box-shadow: 0 10px 28px rgba(31, 29, 26, 0.36);
}
.sel-float-count {
  color: rgba(246, 239, 224, 0.72);
  font-size: 11.5px;
  margin-right: 4px;
}
.sel-float-btn {
  border: none;
  background: transparent;
  color: #f6efe0;
  padding: 5px 8px;
  border-radius: 6px;
  cursor: pointer;
  font-size: 12.5px;
  white-space: nowrap;
}
.sel-float-btn:hover {
  background: rgba(255, 255, 255, 0.14);
}
.sel-float-btn.primary {
  background: var(--accent);
  color: #fff;
  font-weight: 600;
}
.sel-float-btn.primary:hover {
  background: #a83a24;
}
.sel-float-x {
  border: none;
  background: transparent;
  color: rgba(246, 239, 224, 0.7);
  cursor: pointer;
  font-size: 12px;
  padding: 5px 6px;
  border-radius: 6px;
}
.sel-float-x:hover {
  background: rgba(255, 255, 255, 0.14);
  color: #fff;
}
@keyframes sel-pop {
  from {
    opacity: 0;
  }
}
@media (max-width: 1023px) {
  .sel-float {
    font-size: 13px;
  }
  .sel-float-btn {
    padding: 6px 9px;
    font-size: 13px;
  }
}
@media (max-width: 380px) {
  .sel-float-count {
    display: none;
  }
}
</style>
