<script setup lang="ts">
/**
 * D-052：模型的思考過程。
 * - 思考中（active）：展開顯示，文字邊串流邊捲到最底。
 * - 模型開始寫正式回答後（active 變成 false）：自動收起，只留一行「思考過程」，點一下可再展開查看。
 * 思考內容以純文字顯示（不轉 Markdown、不用 v-html）。
 */
import { computed, nextTick, ref, watch } from 'vue';
import { Brain, ChevronRight } from 'lucide-vue-next';

const props = withDefaults(
  defineProps<{
    text: string;
    /** 還在思考、正式回答還沒開始 */
    active?: boolean;
    durationMs?: number | null;
    truncated?: boolean;
  }>(),
  { active: false, durationMs: null, truncated: false }
);

const open = ref(props.active);
const bodyEl = ref<HTMLElement | null>(null);

watch(
  () => props.active,
  (now, before) => {
    if (now) open.value = true;
    else if (before) open.value = false; // 開始寫答案：自動收起
  }
);

watch(
  () => props.text,
  async () => {
    if (!props.active || !open.value) return;
    await nextTick();
    const el = bodyEl.value;
    if (el) el.scrollTop = el.scrollHeight;
  }
);

const label = computed(() => {
  if (props.active) return '思考中…';
  const ms = props.durationMs;
  if (typeof ms === 'number' && ms >= 0) {
    const sec = Math.max(1, Math.round(ms / 1000));
    return `思考過程（約 ${sec} 秒）`;
  }
  return '思考過程';
});

function toggle() {
  if (props.active) return;
  open.value = !open.value;
}
</script>

<template>
  <div v-if="text.trim()" :class="['reasoning-panel', { active, open }]" data-testid="reasoning-panel">
    <button
      type="button"
      class="reasoning-toggle"
      data-testid="reasoning-toggle"
      :aria-expanded="open"
      :disabled="active"
      :title="active ? '模型正在思考，開始回答後會自動收起' : open ? '收起思考過程' : '查看思考過程'"
      @click="toggle"
    >
      <Brain :size="14" />
      <span>{{ label }}</span>
      <span v-if="active" class="reasoning-dot"></span>
      <ChevronRight v-else :size="14" :class="['chev', { rotated: open }]" />
    </button>
    <div v-if="open" ref="bodyEl" class="reasoning-body" data-testid="reasoning-body">{{ text.trim() }}<p v-if="truncated" class="reasoning-note">（思考內容太長，只保存前段）</p></div>
  </div>
</template>

<style scoped>
.reasoning-panel {
  margin: 4px 0 10px;
  border-left: 3px solid var(--t-border-strong, rgba(100, 116, 139, 0.35));
  padding-left: 10px;
}
.reasoning-panel.active {
  border-left-color: #8b5cf6;
}
.reasoning-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: none;
  background: transparent;
  color: var(--t-text-muted, #64748b);
  font-size: 12.5px;
  padding: 2px 6px;
  margin-left: -6px;
  border-radius: 6px;
  cursor: pointer;
}
.reasoning-toggle:disabled {
  cursor: default;
}
/* D-052：hover 只加淺底色、文字改成主文字色（深淺主題都看得清楚） */
.reasoning-toggle:not(:disabled):hover,
.reasoning-toggle:not(:disabled):focus-visible {
  color: var(--t-text, currentColor);
  background: var(--t-surface-hover, rgba(99, 102, 241, 0.08));
}
.reasoning-body:hover {
  color: var(--t-text-muted, #64748b);
  background: transparent;
}
.chev {
  transition: transform 0.15s ease;
}
.chev.rotated {
  transform: rotate(90deg);
}
.reasoning-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #8b5cf6;
  animation: reasoning-pulse 1s ease-in-out infinite;
}
@keyframes reasoning-pulse {
  0%, 100% { opacity: 0.3; }
  50% { opacity: 1; }
}
.reasoning-body {
  margin-top: 4px;
  max-height: 240px;
  overflow-y: auto;
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--t-text-muted, #64748b);
}
.reasoning-note {
  margin: 6px 0 0;
  font-style: italic;
}
</style>
