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
  max-width: 1240px;
  margin: 0 auto;
}

.dash-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 28px;
}

.dash-header h2 {
  font-size: 1.5rem;
  font-weight: 700;
  letter-spacing: -0.01em;
  margin-bottom: 4px;
  color: var(--color-text-main);
}

.subtitle {
  color: var(--color-text-muted);
  font-size: 0.88rem;
}

.estimate-pill {
  background: rgba(59, 130, 246, 0.15);
  color: #60a5fa;
  border: 1px solid rgba(59, 130, 246, 0.3);
  font-size: 0.82rem;
  padding: 5px 12px;
  border-radius: 9999px;
  font-weight: 600;
}

.cards-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(500px, 1fr));
  gap: 20px;
}

.limit-card {
  background: #1e293b;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 18px;
  padding: 22px;
  box-shadow: 0 10px 30px -5px rgba(0, 0, 0, 0.3);
  transition: transform 0.2s ease, border-color 0.2s ease;
}

.limit-card:hover {
  border-color: rgba(59, 130, 246, 0.4);
  transform: translateY(-2px);
}

.card-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 18px;
}

.key-info {
  display: flex;
  align-items: center;
  gap: 8px;
}

.key-alias {
  font-weight: 700;
  font-size: 1.05rem;
  color: #f8fafc;
}

.provider-tag {
  background: rgba(15, 23, 42, 0.7);
  border: 1px solid rgba(255, 255, 255, 0.08);
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 0.72rem;
  text-transform: uppercase;
  color: #94a3b8;
  font-weight: 600;
}

.tier-tag.free {
  background: rgba(16, 185, 129, 0.15);
  color: #34d399;
  border: 1px solid rgba(16, 185, 129, 0.3);
  font-size: 0.72rem;
  padding: 2px 8px;
  border-radius: 6px;
  font-weight: 600;
}

.tier-tag.paid {
  background: rgba(59, 130, 246, 0.15);
  color: #60a5fa;
  border: 1px solid rgba(59, 130, 246, 0.3);
  font-size: 0.72rem;
  padding: 2px 8px;
  border-radius: 6px;
  font-weight: 600;
}

.model-badge {
  font-family: var(--font-mono);
  font-size: 0.8rem;
  color: #38bdf8;
  background: rgba(56, 189, 248, 0.1);
  padding: 3px 8px;
  border-radius: 6px;
  border: 1px solid rgba(56, 189, 248, 0.2);
}

.alert-box.exhausted {
  background: rgba(239, 68, 68, 0.15);
  color: #f87171;
  border: 1px solid rgba(239, 68, 68, 0.3);
  padding: 10px 14px;
  border-radius: 10px;
  font-size: 0.85rem;
  margin-bottom: 18px;
}

.window-metric {
  margin-bottom: 16px;
}

.metric-label {
  display: flex;
  justify-content: space-between;
  font-size: 0.84rem;
  color: #94a3b8;
  margin-bottom: 6px;
}

.metric-val {
  font-family: var(--font-mono);
  font-size: 0.84rem;
  color: #f1f5f9;
  font-weight: 500;
}

.progress-bar {
  height: 8px;
  background: #0f172a;
  border-radius: 9999px;
  overflow: hidden;
  border: 1px solid rgba(255, 255, 255, 0.05);
}

.bar-fill {
  height: 100%;
  border-radius: 9999px;
  transition: width 0.35s cubic-bezier(0.16, 1, 0.3, 1);
}

.bar-fill.ok {
  background: linear-gradient(90deg, #10b981, #059669);
  box-shadow: 0 0 10px rgba(16, 185, 129, 0.4);
}

.bar-fill.warning {
  background: linear-gradient(90deg, #f59e0b, #d97706);
  box-shadow: 0 0 10px rgba(245, 158, 11, 0.4);
}

.bar-fill.exhausted {
  background: linear-gradient(90deg, #ef4444, #dc2626);
  box-shadow: 0 0 10px rgba(239, 68, 68, 0.4);
}

.bar-fill.unconfigured {
  background: #334155;
}

.reset-time {
  font-size: 0.72rem;
  color: #64748b;
  margin-top: 5px;
}

.recent-errors-section {
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
}

.recent-errors-section h4 {
  font-size: 0.82rem;
  margin-bottom: 8px;
  color: #94a3b8;
  text-transform: uppercase;
  letter-spacing: 0.03em;
}

.error-item {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.78rem;
  margin-bottom: 6px;
}

.error-badge {
  background: rgba(239, 68, 68, 0.2);
  color: #f87171;
  padding: 2px 6px;
  border-radius: 4px;
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 600;
}

.error-msg {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #cbd5e1;
}

.loading-state, .empty-state {
  text-align: center;
  padding: 60px 20px;
  color: #64748b;
  font-size: 0.95rem;
}
</style>
