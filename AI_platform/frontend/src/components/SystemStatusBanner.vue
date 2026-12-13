<script setup lang="ts">
/**
 * D-073：頂端提示列 —— 資料庫（MySQL）連不上或後端沒有回應時，直接告訴使用者原因與修法。
 * 原本這兩種情況前端只在主控台記錄錯誤，畫面看起來像「對話清單是空的」。
 * 有問題時每 15 秒自動重新檢查一次，修好後提示列自己消失；也可以按「重新檢查」。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { AlertTriangle, RefreshCw } from 'lucide-vue-next';
import { fetchSystemStatus, type SystemStatusResult } from '../api/systemStatus';

const props = withDefaults(defineProps<{ recheckMs?: number }>(), { recheckMs: 15000 });

const result = ref<SystemStatusResult | null>(null);
const checking = ref(false);
let timer: ReturnType<typeof setTimeout> | null = null;
let controller: AbortController | null = null;
let unmounted = false;

const problem = computed<{ title: string; detail: string } | null>(() => {
  const r = result.value;
  if (!r) return null;
  if (r.kind === 'backend_down') {
    return {
      title: '連不到後端服務',
      detail:
        '請確認 start.bat 開出來的視窗還開著（關掉就要重新執行 start.bat）；視窗裡有紅字錯誤時，可以執行 setup.bat 選 C 檢查。',
    };
  }
  const db = r.status.database;
  if (db && db.ready === false) {
    return {
      title: '資料庫無法使用，對話、金鑰等功能暫時不能用',
      detail: [db.message, db.hint].filter(Boolean).join('。'),
    };
  }
  return null;
});

function scheduleRecheck() {
  if (timer) clearTimeout(timer);
  timer = null;
  if (unmounted || !problem.value) return;
  timer = setTimeout(() => {
    void check();
  }, props.recheckMs);
}

async function check() {
  if (checking.value) return;
  checking.value = true;
  controller?.abort();
  controller = new AbortController();
  try {
    const next = await fetchSystemStatus(controller.signal);
    if (!unmounted) result.value = next;
  } catch {
    // 檢查本身出錯時不打擾使用者
  } finally {
    checking.value = false;
    scheduleRecheck();
  }
}

onMounted(() => {
  void check();
});

onBeforeUnmount(() => {
  unmounted = true;
  if (timer) clearTimeout(timer);
  controller?.abort();
});
</script>

<template>
  <div v-if="problem" class="system-status-banner" role="alert" data-testid="system-status-banner">
    <AlertTriangle :size="16" class="banner-icon" />
    <div class="banner-text">
      <strong data-testid="system-status-title">{{ problem.title }}</strong>
      <span data-testid="system-status-detail">{{ problem.detail }}</span>
    </div>
    <button
      type="button"
      class="banner-btn"
      data-testid="system-status-recheck"
      :disabled="checking"
      @click="check"
    >
      <RefreshCw :size="13" :class="{ spinning: checking }" />
      {{ checking ? '檢查中…' : '重新檢查' }}
    </button>
  </div>
</template>

<style scoped>
.system-status-banner {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 28px;
  background: var(--t-err-bg, rgba(239, 68, 68, 0.12));
  color: var(--t-err-fg, #fca5a5);
  border-bottom: 1px solid var(--t-err-border, rgba(239, 68, 68, 0.3));
  font-size: 0.82rem;
  line-height: 1.5;
}

.banner-icon {
  flex-shrink: 0;
  margin-top: 2px;
}

.banner-text {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.banner-btn {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 8px;
  border: 1px solid var(--t-err-border, rgba(239, 68, 68, 0.3));
  background: transparent;
  color: inherit;
  font-family: inherit;
  font-size: 0.78rem;
  cursor: pointer;
}

.banner-btn:disabled {
  opacity: 0.6;
  cursor: default;
}

.spinning {
  animation: banner-spin 1s linear infinite;
}

@keyframes banner-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
