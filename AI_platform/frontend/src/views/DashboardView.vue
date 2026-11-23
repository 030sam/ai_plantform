<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue';

interface PaidTierSpecs {
  rpm: number;
  tpm: number;
  rpd: string;
  privacy: string;
  pricing?: string;
}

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
  model_display_name?: string;
  billing_mode: string;
  is_deleted: boolean;
  is_current_active?: boolean;
  is_recent_used?: boolean;
  paid_tier_specs?: PaidTierSpecs;
  windows: {
    rpm: LimitWindow;
    tpm: LimitWindow;
    rpd: LimitWindow;
    is_default_baseline?: boolean;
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

function getInitialActiveModel(): string {
  try {
    if (typeof window !== 'undefined' && window.localStorage && typeof window.localStorage.getItem === 'function') {
      return window.localStorage.getItem('ai_platform_selected_model') || 'gemini-2.5-flash';
    }
  } catch (e) {
    // fallback
  }
  return 'gemini-2.5-flash';
}

const cards = ref<DashboardCard[]>([]);
const loading = ref(true);
const activeModel = ref(getInitialActiveModel());
const selectedFilterModel = ref<string>('all');
let pollTimer: any = null;

async function fetchDashboard() {
  try {
    const query = new URLSearchParams({
      active_model: activeModel.value,
    });
    const res = await fetch(`/api/dashboard/limits?${query.toString()}`);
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

// 供前端快速切換檢視的模型清單
const availableModels = computed(() => {
  const models = new Set<string>();
  cards.value.forEach(c => models.add(c.model));
  return Array.from(models);
});

// 根據過濾器篩選展示卡片
const filteredCards = computed(() => {
  if (selectedFilterModel.value === 'all') {
    return cards.value;
  }
  return cards.value.filter(c => c.model === selectedFilterModel.value);
});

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
        <div class="title-row">
          <h2>限流監控儀表板</h2>
          <span class="estimate-pill">📌 本機估算 · 5秒輪詢</span>
        </div>
        <p class="subtitle">
          根據即時用量日誌追蹤 RPM、TPM、RPD 額度狀態，自動標記目前選擇與最近使用的模型。
        </p>
      </div>

      <!-- 模型快速篩選切換標籤 -->
      <div v-if="availableModels.length > 1" class="model-filter-tabs">
        <button
          :class="['filter-btn', { active: selectedFilterModel === 'all' }]"
          @click="selectedFilterModel = 'all'"
        >
          全部卡片 ({{ cards.length }})
        </button>
        <button
          v-for="m in availableModels"
          :key="m"
          :class="['filter-btn', { active: selectedFilterModel === m }]"
          @click="selectedFilterModel = m"
        >
          <span v-if="m === activeModel" class="filter-star">⭐</span>
          {{ m }}
        </button>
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
        v-for="card in filteredCards"
        :key="`${card.api_key_id}-${card.model}`"
        :class="['limit-card', { 'active-model-card': card.is_current_active }]"
      >
        <!-- 卡片頂部資訊 -->
        <div class="card-top">
          <div class="key-info">
            <span class="key-alias">{{ card.alias }}</span>
            <span class="provider-tag">{{ card.provider }}</span>
            <span v-if="card.billing_mode === 'free'" class="tier-tag free">免費額度 (Free Tier)</span>
            <span v-else class="tier-tag paid">付費模式 (Paid)</span>

            <!-- 當前選擇 / 最近使用模型標記 -->
            <span v-if="card.is_current_active" class="active-badge" title="此為您目前在對話室選擇的模型">
              ⭐ 目前對話模型
            </span>
            <span v-else-if="card.is_recent_used" class="recent-badge" title="此為您最近一次發送請求使用的模型">
              🕒 最近使用模型
            </span>
          </div>

          <div class="model-badge">
            {{ card.model_display_name || card.model }}
          </div>
        </div>

        <!-- 警報提示 (若觸發 429) -->
        <div v-if="card.suspected_exhausted.length > 0" class="alert-box exhausted">
          ⚠️ 疑似已觸發 429 額度耗盡：{{ card.suspected_exhausted.join(', ') }} 視窗受限中
        </div>

        <!-- 雙欄配置：若具備免費層，新增「付費方案欄位」對照 -->
        <div v-if="card.paid_tier_specs && card.billing_mode === 'free'" class="tier-comparison-layout">
          <!-- 左側欄位：當前免費層配額 (Free Tier) -->
          <div class="tier-column free-column">
            <div class="col-header">
              <span class="col-title">當前免費層配額 (Free Tier)</span>
              <span class="status-indicator live-free">使用中</span>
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
                重置時間：台北 {{ new Date(card.windows.rpd.resets_at_local).toLocaleTimeString('zh-TW', { hour: '2-digit', minute: '2-digit' }) }} (太平洋午夜)
              </div>
            </div>

            <!-- Google 免費層資料條款提示 -->
            <div class="google-free-disclaimer">
              💡 免費層提示：內容依 Google 條款可能被用於改進服務。
            </div>
          </div>

          <!-- 右側欄位：付費方案規格 (Paid Tier Specs) -->
          <div class="tier-column paid-column">
            <div class="col-header">
              <span class="col-title paid-title">💎 付費方案欄位 (Pay-as-you-go)</span>
              <span class="status-indicator paid-tag">升級規格</span>
            </div>

            <div class="paid-specs-content">
              <div class="paid-spec-item">
                <span class="spec-label">付費 RPM 上限：</span>
                <span class="spec-value highlight">
                  {{ card.paid_tier_specs.rpm.toLocaleString() }} RPM
                  <span class="boost-tag">約 {{ Math.round(card.paid_tier_specs.rpm / (card.windows.rpm.limit || 15)) }}x 提升</span>
                </span>
              </div>

              <div class="paid-spec-item">
                <span class="spec-label">付費 TPM 上限：</span>
                <span class="spec-value highlight">
                  {{ card.paid_tier_specs.tpm.toLocaleString() }} TPM
                </span>
              </div>

              <div class="paid-spec-item">
                <span class="spec-label">付費 RPD 上限：</span>
                <span class="spec-value unlimited">
                  {{ card.paid_tier_specs.rpd }}
                </span>
              </div>

              <div class="paid-spec-item">
                <span class="spec-label">數據隱私條款：</span>
                <span class="spec-value privacy">
                  🛡️ {{ card.paid_tier_specs.privacy }}
                </span>
              </div>

              <div v-if="card.paid_tier_specs.pricing" class="paid-spec-item">
                <span class="spec-label">參考費率：</span>
                <span class="spec-value pricing-note">
                  {{ card.paid_tier_specs.pricing }}
                </span>
              </div>
            </div>

            <div class="paid-action-hint">
              <span>若需提高並發或保密商業資料，可至金鑰管理切換為付費模式。</span>
            </div>
          </div>
        </div>

        <!-- 一般單欄配置 (非免費 Gemini 或已是付費模式) -->
        <div v-else class="single-tier-layout">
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

          <div class="window-metric">
            <div class="metric-label">
              <span>每日請求次數 (RPD)</span>
              <span class="metric-val">
                {{ card.windows.rpd.used }} / {{ card.windows.rpd.limit || '無上限 (付費)' }}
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
              重置時間：台北 {{ new Date(card.windows.rpd.resets_at_local).toLocaleTimeString('zh-TW', { hour: '2-digit', minute: '2-digit' }) }} (太平洋午夜)
            </div>
          </div>

          <div v-if="card.billing_mode === 'paid'" class="paid-active-badge">
            🛡️ 付費模式：享高額度並發與零數據訓練保護
          </div>
        </div>

        <!-- 最近錯誤列表 -->
        <div v-if="card.recent_errors.length > 0" class="recent-errors-section">
          <h4>最近錯誤紀錄</h4>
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
  max-width: 1320px;
  margin: 0 auto;
}

.dash-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 28px;
  flex-wrap: wrap;
  gap: 16px;
}

.title-row {
  display: flex;
  align-items: center;
  gap: 14px;
}

.dash-header h2 {
  font-size: 1.5rem;
  font-weight: 700;
  letter-spacing: -0.01em;
  color: var(--color-text-main, #f8fafc);
  margin: 0;
}

.subtitle {
  color: var(--color-text-muted, #94a3b8);
  font-size: 0.88rem;
  margin-top: 6px;
}

.estimate-pill {
  background: rgba(59, 130, 246, 0.12);
  color: #60a5fa;
  border: 1px solid rgba(59, 130, 246, 0.3);
  font-size: 0.78rem;
  padding: 3px 10px;
  border-radius: 9999px;
  font-weight: 600;
}

.model-filter-tabs {
  display: flex;
  align-items: center;
  gap: 6px;
  background: rgba(15, 23, 42, 0.7);
  padding: 4px;
  border-radius: 10px;
  border: 1px solid rgba(255, 255, 255, 0.08);
}

.filter-btn {
  background: transparent;
  border: none;
  color: #94a3b8;
  padding: 5px 12px;
  border-radius: 6px;
  font-size: 0.8rem;
  cursor: pointer;
  transition: all 0.2s;
  display: flex;
  align-items: center;
  gap: 4px;
}

.filter-btn:hover {
  color: #f8fafc;
  background: rgba(255, 255, 255, 0.05);
}

.filter-btn.active {
  background: #2563eb;
  color: #ffffff;
  font-weight: 600;
  box-shadow: 0 2px 8px rgba(37, 99, 235, 0.3);
}

.filter-star {
  font-size: 0.75rem;
}

.cards-grid {
  display: grid;
  grid-template-columns: 1fr;
  gap: 22px;
}

.limit-card {
  background: linear-gradient(145deg, rgba(30, 41, 59, 0.8), rgba(15, 23, 42, 0.9));
  border: 1px solid rgba(255, 255, 255, 0.09);
  border-radius: 18px;
  padding: 24px;
  box-shadow: 0 10px 30px -5px rgba(0, 0, 0, 0.35);
  transition: transform 0.2s ease, border-color 0.2s ease, box-shadow 0.2s ease;
}

.limit-card.active-model-card {
  border-color: rgba(56, 189, 248, 0.5);
  box-shadow: 0 0 25px rgba(56, 189, 248, 0.15), 0 10px 30px rgba(0, 0, 0, 0.4);
}

.limit-card:hover {
  transform: translateY(-2px);
}

.card-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
  flex-wrap: wrap;
  gap: 10px;
}

.key-info {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.key-alias {
  font-weight: 700;
  font-size: 1.1rem;
  color: #f8fafc;
}

.provider-tag {
  background: rgba(15, 23, 42, 0.7);
  border: 1px solid rgba(255, 255, 255, 0.1);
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

.active-badge {
  background: rgba(56, 189, 248, 0.18);
  color: #38bdf8;
  border: 1px solid rgba(56, 189, 248, 0.45);
  font-size: 0.74rem;
  padding: 2px 10px;
  border-radius: 9999px;
  font-weight: 700;
  letter-spacing: 0.02em;
  box-shadow: 0 0 10px rgba(56, 189, 248, 0.25);
}

.recent-badge {
  background: rgba(245, 158, 11, 0.15);
  color: #fbbf24;
  border: 1px solid rgba(245, 158, 11, 0.35);
  font-size: 0.72rem;
  padding: 2px 8px;
  border-radius: 9999px;
  font-weight: 600;
}

.model-badge {
  font-family: var(--font-mono);
  font-size: 0.85rem;
  font-weight: 600;
  color: #38bdf8;
  background: rgba(56, 189, 248, 0.12);
  padding: 4px 12px;
  border-radius: 8px;
  border: 1px solid rgba(56, 189, 248, 0.25);
}

/* 雙欄對照佈局 */
.tier-comparison-layout {
  display: grid;
  grid-template-columns: 1.15fr 0.95fr;
  gap: 20px;
  margin-bottom: 12px;
}

@media (max-width: 900px) {
  .tier-comparison-layout {
    grid-template-columns: 1fr;
  }
}

.tier-column {
  background: rgba(15, 23, 42, 0.65);
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 14px;
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
}

.paid-column {
  background: linear-gradient(160deg, rgba(15, 23, 42, 0.75), rgba(30, 27, 75, 0.25));
  border: 1px solid rgba(139, 92, 246, 0.3);
}

.col-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
  padding-bottom: 10px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}

.col-title {
  font-size: 0.88rem;
  font-weight: 700;
  color: #f1f5f9;
}

.paid-title {
  color: #c084fc;
}

.status-indicator {
  font-size: 0.72rem;
  padding: 2px 8px;
  border-radius: 6px;
  font-weight: 600;
}

.live-free {
  background: rgba(16, 185, 129, 0.15);
  color: #34d399;
  border: 1px solid rgba(16, 185, 129, 0.3);
}

.paid-tag {
  background: rgba(139, 92, 246, 0.2);
  color: #c084fc;
  border: 1px solid rgba(139, 92, 246, 0.4);
}

/* 付費規格清單 */
.paid-specs-content {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-bottom: 16px;
}

.paid-spec-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.spec-label {
  font-size: 0.78rem;
  color: #94a3b8;
}

.spec-value {
  font-size: 0.88rem;
  color: #e2e8f0;
  font-weight: 600;
}

.spec-value.highlight {
  color: #38bdf8;
  font-family: var(--font-mono);
  display: flex;
  align-items: center;
  gap: 6px;
}

.boost-tag {
  font-size: 0.72rem;
  background: rgba(16, 185, 129, 0.18);
  color: #34d399;
  border: 1px solid rgba(16, 185, 129, 0.35);
  padding: 1px 6px;
  border-radius: 4px;
}

.spec-value.unlimited {
  color: #a78bfa;
}

.spec-value.privacy {
  color: #34d399;
  font-size: 0.82rem;
  line-height: 1.35;
}

.pricing-note {
  font-size: 0.8rem;
  color: #cbd5e1;
}

.paid-action-hint {
  margin-top: auto;
  font-size: 0.74rem;
  color: #64748b;
  line-height: 1.4;
  padding-top: 10px;
  border-top: 1px dashed rgba(255, 255, 255, 0.08);
}

/* 指標進度條樣式 */
.window-metric {
  margin-bottom: 14px;
}

.metric-label {
  display: flex;
  justify-content: space-between;
  font-size: 0.82rem;
  color: #94a3b8;
  margin-bottom: 5px;
}

.metric-val {
  font-family: var(--font-mono);
  font-size: 0.82rem;
  color: #f1f5f9;
  font-weight: 500;
}

.progress-bar {
  height: 7px;
  background: #0f172a;
  border-radius: 9999px;
  overflow: hidden;
  border: 1px solid rgba(255, 255, 255, 0.06);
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

.google-free-disclaimer {
  margin-top: auto;
  font-size: 0.75rem;
  color: #fbbf24;
  background: rgba(245, 158, 11, 0.08);
  border: 1px solid rgba(245, 158, 11, 0.2);
  padding: 6px 10px;
  border-radius: 6px;
  line-height: 1.4;
}

.paid-active-badge {
  font-size: 0.82rem;
  color: #60a5fa;
  background: rgba(59, 130, 246, 0.1);
  border: 1px solid rgba(59, 130, 246, 0.25);
  padding: 8px 12px;
  border-radius: 8px;
  margin-top: 14px;
}

.recent-errors-section {
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
}

.recent-errors-section h4 {
  font-size: 0.8rem;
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
