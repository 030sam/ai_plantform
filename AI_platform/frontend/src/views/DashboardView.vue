<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue';

interface LimitWindow {
  used: number;
  limit: number | null;
  remaining: number | null;
  status: 'ok' | 'warning' | 'exhausted' | 'unconfigured';
  resets_at_local?: string;
}

interface DashboardCard {
  api_key_id: number;
  alias: string;
  provider: string;
  model: string;
  billing_mode: string;
  is_deleted: boolean;
  windows: {
    rpm: LimitWindow;
    tpm: LimitWindow;
    rpd: LimitWindow;
  };
  suspected_exhausted: string[];
  recent_errors: Array<{
    at: string;
    http_status: number;
    error_code: string;
    message: string;
    retry_after_seconds?: number;
  }>;
}

const cards = ref<DashboardCard[]>([]);
const loading = ref(true);
let pollTimer: any = null;

async function fetchDashboard() {
  try {
    const res = await fetch('/api/dashboard/limits');
    if (res.ok) {
      const data = await res.json();
      cards.value = data.cards || [];
    }
  } catch (err) {
    console.error('更新儀表板失敗:', err);
  } finally {
    loading.value = false;
  }
}

onMounted(() => {
  fetchDashboard();
  pollTimer = setInterval(fetchDashboard, 5000); // 5 秒自動輪詢
});

onUnmounted(() => {
  if (pollTimer) clearInterval(pollTimer);
});

function getProgressPercent(used: number, limit: number | null): number {
  if (!limit) return 0;
  return Math.min(Math.round((used / limit) * 100), 100);
}
</script>

<template>
  <div class="dashboard-page">
    <header class="dash-header">
      <div>
        <h2>限流監控儀表板</h2>
        <p class="subtitle">
          以本機用量日誌即時推估 RPM、TPM、RPD 額度狀態 (每 5 秒自動重新整理)
        </p>
      </div>
      <div class="estimate-pill">
        📌 本機估算
      </div>
    </header>

    <div v-if="loading && cards.length === 0" class="loading-state">
      正在載入額度監控數據...
    </div>

    <div v-else-if="cards.length === 0" class="empty-state">
      尚未配置任何可用 API Key，請先至金鑰管理頁新增。
    </div>

    <div v-else class="cards-grid">
      <div
        v-for="card in cards"
        :key="`${card.api_key_id}-${card.model}`"
        class="limit-card"
      >
        <div class="card-top">
          <div class="key-info">
            <span class="key-alias">{{ card.alias }}</span>
            <span class="provider-tag">{{ card.provider }}</span>
            <span v-if="card.billing_mode === 'free'" class="tier-tag free">免費額度 (Free Tier)</span>
            <span v-else class="tier-tag paid">付費 (Paid)</span>
          </div>
          <div class="model-badge">
            {{ card.model }}
          </div>
        </div>

        <!-- 警報提示 -->
        <div v-if="card.suspected_exhausted.length > 0" class="alert-box exhausted">
          ⚠️ 疑似已觸發 429 額度耗盡：{{ card.suspected_exhausted.join(', ') }} 視窗受限中
        </div>

        <!-- RPM 進度條 -->
        <div class="window-metric">
          <div class="metric-label">
            <span>每分鐘請求數 (RPM)</span>
            <span class="metric-val">
              {{ card.windows.rpm.used }} / {{ card.windows.rpm.limit || '未設定' }}
              <span v-if="card.windows.rpm.limit">({{ getProgressPercent(card.windows.rpm.used, card.windows.rpm.limit) }}%)</span>
            </span>
          </div>
          <div class="progress-bar">
            <div
              class="bar-fill"
              :class="card.windows.rpm.status"
              :style="{ width: `${getProgressPercent(card.windows.rpm.used, card.windows.rpm.limit)}%` }"
            ></div>
          </div>
        </div>

        <!-- TPM 進度條 -->
        <div class="window-metric">
          <div class="metric-label">
            <span>每分鐘輸入 Token (TPM)</span>
            <span class="metric-val">
              {{ card.windows.tpm.used.toLocaleString() }} / {{ card.windows.tpm.limit ? card.windows.tpm.limit.toLocaleString() : '未設定' }}
            </span>
          </div>
          <div class="progress-bar">
            <div
              class="bar-fill"
              :class="card.windows.tpm.status"
              :style="{ width: `${getProgressPercent(card.windows.tpm.used, card.windows.tpm.limit)}%` }"
            ></div>
          </div>
        </div>

        <!-- RPD 進度條 -->
        <div class="window-metric">
          <div class="metric-label">
            <span>每日請求次數 (RPD)</span>
            <span class="metric-val">
              {{ card.windows.rpd.used }} / {{ card.windows.rpd.limit || '未設定' }}
            </span>
          </div>
          <div class="progress-bar">
            <div
              class="bar-fill"
              :class="card.windows.rpd.status"
              :style="{ width: `${getProgressPercent(card.windows.rpd.used, card.windows.rpd.limit)}%` }"
            ></div>
          </div>
          <div class="reset-time" v-if="card.windows.rpd.resets_at_local">
            重置時間：台北時間 {{ new Date(card.windows.rpd.resets_at_local).toLocaleTimeString('zh-TW', { hour: '2-digit', minute: '2-digit' }) }} (太平洋午夜)
          </div>
        </div>

        <!-- 最近錯誤列表 -->
        <div v-if="card.recent_errors.length > 0" class="recent-errors-section">
          <h4>最近錯誤 (Recent Errors)</h4>
          <div class="error-item" v-for="err in card.recent_errors.slice(0, 3)" :key="err.at">
            <span class="error-badge">{{ err.http_status }} {{ err.error_code }}</span>
            <span class="error-msg">{{ err.message }}</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.dashboard-page {
  padding: 32px 40px;
  max-width: 1200px;
  margin: 0 auto;
}

.dash-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 24px;
}

.dash-header h2 {
  font-size: 1.5rem;
  margin-bottom: 4px;
}

.subtitle {
  color: var(--color-text-muted);
  font-size: 0.9rem;
}

.estimate-pill {
  background-color: var(--color-primary-subtle);
  color: var(--color-primary);
  font-size: 0.85rem;
  padding: 4px 10px;
  border-radius: var(--radius-sm);
  font-weight: 500;
}

.cards-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(480px, 1fr));
  gap: 20px;
}

.limit-card {
  background-color: var(--color-bg-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: 20px;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05);
}

.card-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
}

.key-info {
  display: flex;
  align-items: center;
  gap: 8px;
}

.key-alias {
  font-weight: 600;
  font-size: 1.05rem;
}

.provider-tag {
  background-color: var(--color-bg-base);
  padding: 2px 6px;
  border-radius: var(--radius-sm);
  font-size: 0.75rem;
  text-transform: uppercase;
}

.tier-tag.free {
  background-color: #fef3c7;
  color: #b45309;
  font-size: 0.75rem;
  padding: 2px 6px;
  border-radius: var(--radius-sm);
}

.tier-tag.paid {
  background-color: #dbeafe;
  color: #1e40af;
  font-size: 0.75rem;
  padding: 2px 6px;
  border-radius: var(--radius-sm);
}

.model-badge {
  font-family: var(--font-mono);
  font-size: 0.8rem;
  color: var(--color-text-muted);
}

.alert-box.exhausted {
  background-color: #fef2f2;
  color: var(--color-error);
  border: 1px solid #fecaca;
  padding: 8px 12px;
  border-radius: var(--radius-md);
  font-size: 0.85rem;
  margin-bottom: 16px;
}

.window-metric {
  margin-bottom: 14px;
}

.metric-label {
  display: flex;
  justify-content: space-between;
  font-size: 0.85rem;
  margin-bottom: 6px;
}

.metric-val {
  font-family: var(--font-mono);
  font-size: 0.85rem;
}

.progress-bar {
  height: 8px;
  background-color: var(--color-bg-base);
  border-radius: var(--radius-sm);
  overflow: hidden;
}

.bar-fill {
  height: 100%;
  transition: width 0.3s ease;
}

.bar-fill.ok { background-color: var(--color-success); }
.bar-fill.warning { background-color: var(--color-warning); }
.bar-fill.exhausted { background-color: var(--color-error); }
.bar-fill.unconfigured { background-color: var(--color-border); }

.reset-time {
  font-size: 0.75rem;
  color: var(--color-text-subtle);
  margin-top: 4px;
}

.recent-errors-section {
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px dashed var(--color-border);
}

.recent-errors-section h4 {
  font-size: 0.85rem;
  margin-bottom: 8px;
  color: var(--color-text-muted);
}

.error-item {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.8rem;
  margin-bottom: 4px;
}

.error-badge {
  background-color: #fee2e2;
  color: var(--color-error);
  padding: 1px 4px;
  border-radius: 2px;
  font-family: var(--font-mono);
  font-size: 0.75rem;
}

.error-msg {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
