<script setup lang="ts">
// D-060：畫面聚焦式新手導覽
// 做法：在要介紹的元件上放一個透明框，框外用超大陰影把整個畫面變暗（「挖洞」效果），
// 旁邊放說明卡片。導覽期間攔下滑鼠點擊與 Enter 等按鍵，避免誤送訊息或誤點按鈕。
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue';
import { TOUR_STEPS, TOUR_STORAGE_KEY, TOUR_VERSION, type TourStep, type TourTab } from './tourSteps';

const props = withDefaults(
  defineProps<{
    isOpen: boolean;
    currentTab: TourTab;
    steps?: TourStep[];
  }>(),
  { steps: () => TOUR_STEPS },
);

const emit = defineEmits<{
  (e: 'close', reason: 'finish' | 'skip'): void;
  (e: 'navigateTab', tab: TourTab): void;
}>();

const SPOT_PADDING = 6;
const CARD_GAP = 14;
const VIEW_MARGIN = 12;
/** 切換分頁後，等元件出現最多等多久 */
const WAIT_AFTER_TAB_MS = 2000;
/** 同一分頁裡等元件出現最多等多久（例如思考按鈕本來就不存在） */
const WAIT_SAME_TAB_MS = 400;
const POLL_MS = 100;
/** 元件位置可能因動畫、載入而變動，開著時定期重新量 */
const TRACK_MS = 250;

interface Box {
  top: number;
  left: number;
  width: number;
  height: number;
}

const index = ref(0);
/** 按「跳過」或 Esc 後先問一次，避免誤按就離開（PO 2026-12-09：第一次一定要跑導覽，跳過由使用者決定） */
const confirmingSkip = ref(false);
const resolving = ref(false);
const targetEl = ref<HTMLElement | null>(null);
const spot = ref<Box | null>(null);
const cardEl = ref<HTMLElement | null>(null);
const cardPos = ref<{ top: number; left: number; placement: string; arrow: number } | null>(null);

const step = computed(() => props.steps[index.value]);
const total = computed(() => props.steps.length);
const isFirst = computed(() => index.value === 0);
const isLast = computed(() => index.value === total.value - 1);
const progressPct = computed(() => ((index.value + 1) / total.value) * 100);
const isMissing = computed(() => !resolving.value && step.value.targets.length > 0 && !targetEl.value);

let resolveToken = 0;
let trackTimer: ReturnType<typeof setInterval> | null = null;

function isVisible(el: Element): el is HTMLElement {
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0;
}

function findTarget(s: TourStep): HTMLElement | null {
  for (const sel of s.targets) {
    const list = document.querySelectorAll(sel);
    for (const el of Array.from(list)) {
      if (isVisible(el)) return el;
    }
  }
  return null;
}

function sleep(ms: number) {
  return new Promise<void>((resolve) => setTimeout(resolve, ms));
}

async function resolveStep() {
  const token = ++resolveToken;
  const s = step.value;
  resolving.value = true;

  let switched = false;
  if (s.tab !== props.currentTab) {
    // 換分頁時原本的元件會消失，先把聚焦框拿掉
    targetEl.value = null;
    spot.value = null;
    cardPos.value = null;
    emit('navigateTab', s.tab);
    switched = true;
  }
  await nextTick();

  let el: HTMLElement | null = null;
  if (s.targets.length > 0) {
    const deadline = Date.now() + (switched ? WAIT_AFTER_TAB_MS : WAIT_SAME_TAB_MS);
    el = findTarget(s);
    if (!el) {
      // 不要讓新步驟的說明停在上一個元件上
      spot.value = null;
      cardPos.value = null;
    }
    while (!el && Date.now() < deadline) {
      await sleep(POLL_MS);
      if (token !== resolveToken) return;
      el = findTarget(s);
    }
  }
  if (token !== resolveToken) return;

  targetEl.value = el;
  if (el) {
    const r = el.getBoundingClientRect();
    const outOfView = r.top < 0 || r.bottom > window.innerHeight || r.left < 0 || r.right > window.innerWidth;
    if (outOfView && typeof el.scrollIntoView === 'function') {
      el.scrollIntoView({ block: 'center', inline: 'nearest' });
    }
  }
  resolving.value = false;
  await nextTick();
  measure();
}

function measure() {
  const el = targetEl.value;
  if (el && !el.isConnected) {
    // 元件被重新渲染（例如分頁切換後重新載入），重新找一次
    const again = findTarget(step.value);
    targetEl.value = again;
    if (!again) {
      spot.value = null;
      cardPos.value = null;
      return;
    }
  }
  const cur = targetEl.value;
  if (!cur) {
    spot.value = null;
    cardPos.value = null;
    return;
  }
  const r = cur.getBoundingClientRect();
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  // 框限制在畫面內，避免超大元件（如整個側欄）的框跑出畫面
  const top = Math.max(r.top - SPOT_PADDING, 2);
  const left = Math.max(r.left - SPOT_PADDING, 2);
  const bottom = Math.min(r.bottom + SPOT_PADDING, vh - 2);
  const right = Math.min(r.right + SPOT_PADDING, vw - 2);
  spot.value = { top, left, width: Math.max(right - left, 0), height: Math.max(bottom - top, 0) };
  placeCard();
}

function placeCard() {
  const s = spot.value;
  const card = cardEl.value;
  if (!s || !card) {
    cardPos.value = null;
    return;
  }
  const cw = card.offsetWidth || 360;
  const ch = card.offsetHeight || 240;
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const cx = s.left + s.width / 2;
  const cy = s.top + s.height / 2;

  const clampX = (x: number) => Math.min(Math.max(x, VIEW_MARGIN), Math.max(vw - cw - VIEW_MARGIN, VIEW_MARGIN));
  const clampY = (y: number) => Math.min(Math.max(y, VIEW_MARGIN), Math.max(vh - ch - VIEW_MARGIN, VIEW_MARGIN));

  const candidates = [
    { placement: 'bottom', fits: s.top + s.height + CARD_GAP + ch <= vh - VIEW_MARGIN, top: s.top + s.height + CARD_GAP, left: clampX(cx - cw / 2) },
    { placement: 'top', fits: s.top - CARD_GAP - ch >= VIEW_MARGIN, top: s.top - CARD_GAP - ch, left: clampX(cx - cw / 2) },
    { placement: 'right', fits: s.left + s.width + CARD_GAP + cw <= vw - VIEW_MARGIN, top: clampY(cy - ch / 2), left: s.left + s.width + CARD_GAP },
    { placement: 'left', fits: s.left - CARD_GAP - cw >= VIEW_MARGIN, top: clampY(cy - ch / 2), left: s.left - CARD_GAP - cw },
  ];
  const pick = candidates.find((c) => c.fits);
  if (!pick) {
    // 元件太大，放不下時把卡片放在畫面下方中央，蓋在元件上
    cardPos.value = { top: clampY(vh - ch - VIEW_MARGIN * 2), left: clampX(vw / 2 - cw / 2), placement: 'over', arrow: 0 };
    return;
  }
  const arrow =
    pick.placement === 'bottom' || pick.placement === 'top'
      ? Math.min(Math.max(cx - pick.left, 18), cw - 18)
      : Math.min(Math.max(cy - pick.top, 18), ch - 18);
  cardPos.value = { top: pick.top, left: pick.left, placement: pick.placement, arrow };
}

const spotStyle = computed(() => {
  const s = spot.value;
  if (!s) return {};
  return { top: `${s.top}px`, left: `${s.left}px`, width: `${s.width}px`, height: `${s.height}px` };
});

const cardStyle = computed(() => {
  const p = cardPos.value;
  if (!p) return {};
  return { top: `${p.top}px`, left: `${p.left}px`, '--arrow': `${p.arrow}px` } as Record<string, string>;
});

const centered = computed(() => !spot.value);

function saveDone() {
  try {
    localStorage.setItem(TOUR_STORAGE_KEY, TOUR_VERSION);
  } catch (e) {
    console.error('無法寫入 localStorage:', e);
  }
}

function next() {
  if (isLast.value) {
    finish();
  } else {
    index.value++;
  }
}

function prev() {
  if (!isFirst.value) index.value--;
}

function finish() {
  saveDone();
  emit('close', 'finish');
}

function skip() {
  confirmingSkip.value = true;
}

function cancelSkip() {
  confirmingSkip.value = false;
}

function confirmSkip() {
  confirmingSkip.value = false;
  saveDone();
  emit('close', 'skip');
}

function onKeydown(e: KeyboardEvent) {
  if (!props.isOpen) return;
  const handled = ['Escape', 'ArrowRight', 'ArrowLeft', 'Enter'];
  if (!handled.includes(e.key)) return;
  // 攔下按鍵，避免 Enter 送出輸入框的訊息、方向鍵移動游標
  e.preventDefault();
  e.stopPropagation();
  if (confirmingSkip.value) {
    // 確認跳過時：Esc＝繼續導覽，Enter＝確定跳過，方向鍵不動作
    if (e.key === 'Escape') cancelSkip();
    else if (e.key === 'Enter') confirmSkip();
    return;
  }
  if (e.key === 'Escape') skip();
  else if (e.key === 'ArrowRight' || e.key === 'Enter') next();
  else if (e.key === 'ArrowLeft') prev();
}

function onViewportChange() {
  if (props.isOpen && !resolving.value) measure();
}

function start() {
  index.value = 0;
  confirmingSkip.value = false;
  // 讓輸入框失去焦點，導覽期間打字不會進到輸入框
  const active = document.activeElement as HTMLElement | null;
  if (active && typeof active.blur === 'function' && active !== document.body) active.blur();
  window.addEventListener('keydown', onKeydown, true);
  window.addEventListener('resize', onViewportChange);
  window.addEventListener('scroll', onViewportChange, true);
  trackTimer = setInterval(onViewportChange, TRACK_MS);
  void resolveStep();
}

function stop() {
  resolveToken++;
  window.removeEventListener('keydown', onKeydown, true);
  window.removeEventListener('resize', onViewportChange);
  window.removeEventListener('scroll', onViewportChange, true);
  if (trackTimer) {
    clearInterval(trackTimer);
    trackTimer = null;
  }
  targetEl.value = null;
  spot.value = null;
  cardPos.value = null;
}

watch(
  () => props.isOpen,
  (open) => {
    if (open) start();
    else stop();
  },
);

watch(index, () => {
  if (props.isOpen) void resolveStep();
});

onMounted(() => {
  if (props.isOpen) start();
});

onBeforeUnmount(stop);

defineExpose({ index, measure, confirmingSkip });
</script>

<template>
  <div v-if="isOpen" class="tour-root" data-testid="guided-tour">
    <!-- 攔下對頁面的點擊；畫面變暗由聚焦框的陰影或整片遮罩負責 -->
    <div :class="['tour-blocker', { dim: centered }]" data-testid="tour-blocker"></div>

    <div v-if="spot" class="tour-spot" :style="spotStyle" data-testid="tour-spot"></div>

    <div
      ref="cardEl"
      :class="['tour-card', centered ? 'is-centered' : `place-${cardPos?.placement ?? 'pending'}`, { hidden: !centered && !cardPos }]"
      :style="centered ? {} : cardStyle"
      role="dialog"
      aria-modal="true"
      :aria-label="step.title"
      data-testid="tour-card"
    >
      <span v-if="!centered && cardPos && cardPos.placement !== 'over'" class="tour-arrow"></span>

      <header class="tour-head">
        <span class="tour-icon">{{ step.icon }}</span>
        <span class="tour-count" data-testid="tour-count">{{ index + 1 }} / {{ total }}</span>
        <button type="button" class="tour-skip" title="跳過導覽 (Esc)" data-testid="tour-skip" @click="skip">跳過 ✕</button>
      </header>

      <div class="tour-progress"><span :style="{ width: progressPct + '%' }"></span></div>

      <h3 class="tour-title" data-testid="tour-title">{{ step.title }}</h3>

      <p v-if="resolving && !spot" class="tour-loading">正在切換畫面…</p>
      <template v-else>
        <p class="tour-body">{{ step.body }}</p>
        <ul v-if="step.points && step.points.length" class="tour-points">
          <li v-for="(p, i) in step.points" :key="i">{{ p }}</li>
        </ul>
        <p v-if="isMissing && step.missingHint" class="tour-missing" data-testid="tour-missing">
          {{ step.missingHint }}
        </p>
      </template>

      <div v-if="confirmingSkip" class="tour-confirm" data-testid="tour-skip-confirm">
        <p>確定要跳過新手導覽嗎？之後可以隨時按右上角「新手指引」重看。</p>
        <div class="tour-foot">
          <button type="button" class="tour-btn ghost" data-testid="tour-skip-cancel" @click="cancelSkip">繼續導覽</button>
          <button type="button" class="tour-btn primary" data-testid="tour-skip-confirm-btn" @click="confirmSkip">確定跳過</button>
        </div>
      </div>

      <footer v-else class="tour-foot">
        <button type="button" class="tour-btn ghost" data-testid="tour-prev" :disabled="isFirst" @click="prev">上一步</button>
        <button
          type="button"
          :class="['tour-btn', 'primary', { finish: isLast }]"
          data-testid="tour-next"
          @click="next"
        >
          {{ isLast ? '開始使用 🚀' : '下一步 →' }}
        </button>
      </footer>
    </div>
  </div>
</template>

<style scoped>
.tour-root {
  position: fixed;
  inset: 0;
  z-index: 2000;
}

.tour-blocker {
  position: absolute;
  inset: 0;
  background: transparent;
  transition: background-color 0.2s ease;
}

.tour-blocker.dim {
  background: var(--t-tour-dim);
}

.tour-spot {
  position: fixed;
  border-radius: 12px;
  box-shadow: 0 0 0 9999px var(--t-tour-dim);
  outline: 2px solid var(--t-tour-ring);
  outline-offset: 0;
  pointer-events: none;
  transition: top 0.25s cubic-bezier(0.16, 1, 0.3, 1), left 0.25s cubic-bezier(0.16, 1, 0.3, 1),
    width 0.25s cubic-bezier(0.16, 1, 0.3, 1), height 0.25s cubic-bezier(0.16, 1, 0.3, 1);
  animation: tour-pulse 1.8s ease-in-out infinite;
}

@keyframes tour-pulse {
  0%,
  100% {
    outline-color: var(--t-tour-ring);
  }
  50% {
    outline-color: var(--t-tour-ring-soft);
  }
}

.tour-card {
  position: fixed;
  width: min(360px, calc(100vw - 24px));
  max-height: calc(100vh - 24px);
  overflow-y: auto;
  padding: 16px 18px 14px;
  border-radius: 16px;
  background: var(--t-pop-bg);
  color: var(--t-text);
  border: 1px solid var(--t-border-accent);
  box-shadow: var(--t-shadow-pop);
  font-size: 0.86rem;
  line-height: 1.6;
  transition: top 0.25s cubic-bezier(0.16, 1, 0.3, 1), left 0.25s cubic-bezier(0.16, 1, 0.3, 1);
}

.tour-card.is-centered {
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  width: min(440px, calc(100vw - 24px));
}

.tour-card.hidden {
  visibility: hidden;
  top: 0;
  left: 0;
}

.tour-arrow {
  position: absolute;
  width: 12px;
  height: 12px;
  background: var(--t-pop-bg);
  border: 1px solid var(--t-border-accent);
  transform: rotate(45deg);
}

.place-bottom .tour-arrow {
  top: -7px;
  left: calc(var(--arrow) - 6px);
  border-right: none;
  border-bottom: none;
}

.place-top .tour-arrow {
  bottom: -7px;
  left: calc(var(--arrow) - 6px);
  border-left: none;
  border-top: none;
}

.place-right .tour-arrow {
  left: -7px;
  top: calc(var(--arrow) - 6px);
  border-top: none;
  border-right: none;
}

.place-left .tour-arrow {
  right: -7px;
  top: calc(var(--arrow) - 6px);
  border-bottom: none;
  border-left: none;
}

.tour-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.tour-icon {
  font-size: 1.2rem;
}

.tour-count {
  font-family: var(--font-mono, monospace);
  font-size: 0.74rem;
  color: var(--t-primary-text);
  font-weight: 600;
}

.tour-skip {
  margin-left: auto;
  background: transparent;
  border: 1px solid var(--t-border-strong);
  color: var(--t-text-muted);
  border-radius: 8px;
  padding: 3px 10px;
  font-family: inherit;
  font-size: 0.75rem;
  cursor: pointer;
}

.tour-skip:hover {
  color: var(--t-text);
  border-color: var(--t-border-strong);
}

.tour-progress {
  margin: 10px 0 12px;
  height: 3px;
  border-radius: 3px;
  background: var(--t-hover-fill);
  overflow: hidden;
}

.tour-progress span {
  display: block;
  height: 100%;
  background: linear-gradient(90deg, #6366f1, #38bdf8);
  transition: width 0.25s ease;
}

.tour-title {
  margin: 0 0 6px;
  font-size: 1.02rem;
  font-weight: 700;
  color: var(--t-text);
}

.tour-body {
  margin: 0;
  color: var(--t-text-soft);
}

.tour-loading {
  margin: 0;
  color: var(--t-text-muted);
}

.tour-points {
  margin: 8px 0 0;
  padding-left: 1.1em;
  color: var(--t-text-soft);
}

.tour-points li {
  margin: 2px 0;
}

.tour-missing {
  margin: 10px 0 0;
  padding: 8px 10px;
  border-radius: 10px;
  background: var(--t-warn-bg);
  border: 1px solid var(--t-warn-border);
  color: var(--t-warn-fg);
  font-size: 0.8rem;
}

.tour-confirm {
  margin-top: 14px;
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--t-primary-soft);
  border: 1px solid var(--t-border-accent);
}

.tour-confirm p {
  margin: 0;
  color: var(--t-primary-text);
}

.tour-confirm .tour-foot {
  margin-top: 10px;
}

.tour-foot {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 14px;
}

.tour-btn {
  padding: 7px 14px;
  border-radius: 10px;
  font-family: inherit;
  font-size: 0.82rem;
  font-weight: 600;
  cursor: pointer;
  border: 1px solid transparent;
}

.tour-btn.ghost {
  background: transparent;
  border-color: var(--t-border-strong);
  color: var(--t-text-soft);
}

.tour-btn.ghost:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.tour-btn.primary {
  background: var(--t-primary-grad);
  color: var(--t-on-primary);
  box-shadow: 0 6px 14px -4px var(--t-primary-shadow);
}

.tour-btn.primary:hover {
  filter: brightness(1.08);
}

@media (prefers-reduced-motion: reduce) {
  .tour-spot,
  .tour-card,
  .tour-progress span {
    transition: none;
    animation: none;
  }
}
</style>
