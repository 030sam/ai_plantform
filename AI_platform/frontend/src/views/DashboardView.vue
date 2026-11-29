<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from 'vue';
import UsageAnalytics from '../components/dashboard/UsageAnalytics.vue';

interface ReferenceMeta {
  last_reviewed: string | null;
  stale: boolean;
  stale_days: number | null;
  is_loaded: boolean;
}

interface LimitWindow {
  used: number;
  limit: number | null;
  remaining: number | null;
  status: 'ok' | 'warning' | 'exhausted' | 'unconfigured' | 'reference_only';
  source: 'user' | 'reference_verified' | 'reference_unverified' | 'none';
  source_verified_at?: string | null;
  resets_at_local?: string;
}

interface PaidUsage {
  tokens: number;
  usd: number | null;
  has_unknown_cost?: boolean;
  is_estimated: boolean;
  spend_10min_usd: number;
  spend_limit_10min_usd: number | null;
  soft_limit_usd: number | null;
  hard_limit_usd: number | null;
  soft_limit_progress: number | null;
  hard_limit_progress: number | null;
}

interface DashboardCard {
  api_key_id: number;
  alias: string;
  provider: string;
  model: string;
  mode: 'free' | 'paid';
  billing_mode: string;
  tier: string;
  tier_mismatch_warning?: string | null;
  is_deleted: boolean;
  is_current_active?: boolean;
  is_recent_used?: boolean;
  doc_url?: string | null;
  view_limits_url?: string | null;
  windows: {
    rpm: LimitWindow;
    tpm: LimitWindow;
    rpd: LimitWindow;
  };
  usage?: PaidUsage | null;
  suspected_exhausted: string[];
  recent_errors: Array<{
    id?: number;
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

function getInitialActiveKeyId(): number | null {
  try {
    if (typeof window !== 'undefined' && window.localStorage && typeof window.localStorage.getItem === 'function') {
      const raw = window.localStorage.getItem('ai_platform_selected_key_id');
      if (raw) {
        const parsed = Number(raw);
        if (!Number.isNaN(parsed) && parsed > 0) return parsed;
      }
    }
  } catch (e) {
    // fallback
  }
  return null;
}

const cards = ref<DashboardCard[]>([]);
const referenceMeta = ref<ReferenceMeta | null>(null);
const loading = ref(true);
const activeModel = ref(getInitialActiveModel());
const activeKeyId = ref<number | null>(getInitialActiveKeyId());
const selectedKeyFilter = ref<string>('current');
const includeDeletedKeys = ref(false);
const selectedFilterModel = ref<string>('all');
let pollTimer: any = null;
// P3-07：分頁切換（限流監控／用量分析）
const activeTab = ref<'limits' | 'usage'>('limits');

async function fetchDashboard() {
  try {
    activeKeyId.value = getInitialActiveKeyId();
    const query = new URLSearchParams({
      active_model: activeModel.value,
    });
    if (includeDeletedKeys.value) {
      query.set('include_deleted', 'true');
    }
    const res = await fetch(`/api/dashboard/limits?${query.toString()}`);
    if (res.ok) {
      const data = await res.json();
      cards.value = data.cards || [];
      referenceMeta.value = data.reference_meta || null;
    }
  } catch (err) {
    console.error('更新儀表板失敗:', err);
  } finally {
    loading.value = false;
  }
}

// 供畫面切換檢視的 API Key 清單
const availableKeys = computed(() => {
  const map = new Map<number, { api_key_id: number; alias: string; provider: string; is_deleted: boolean }>();
  for (const c of cards.value) {
    if (!map.has(c.api_key_id)) {
      map.set(c.api_key_id, {
        api_key_id: c.api_key_id,
        alias: c.alias,
        provider: c.provider,
        is_deleted: c.is_deleted,
      });
    }
  }
  return Array.from(map.values());
});

// 判定目前正在使用的 API Key ID（優先取對話室選擇，否則取最近使用或第一把）
const effectiveActiveKeyId = computed<number | null>(() => {
  if (activeKeyId.value !== null && availableKeys.value.some(k => k.api_key_id === activeKeyId.value)) {
    return activeKeyId.value;
  }
  const activeCard = cards.value.find(c => c.is_recent_used) || cards.value.find(c => c.is_current_active);
  if (activeCard) return activeCard.api_key_id;
  return availableKeys.value[0]?.api_key_id ?? null;
});

const currentActiveKeyAlias = computed(() => {
  if (effectiveActiveKeyId.value === null) return '';
  return availableKeys.value.find(k => k.api_key_id === effectiveActiveKeyId.value)?.alias ?? '';
});

// 先依 API Key 選項過濾卡片（預設僅顯示目前使用的 API Key）
const keyFilteredCards = computed(() => {
  if (selectedKeyFilter.value === 'all') {
    return cards.value;
  }
  if (selectedKeyFilter.value.startsWith('key:')) {
    const targetId = Number(selectedKeyFilter.value.slice(4));
    return cards.value.filter(c => c.api_key_id === targetId);
  }
  if (effectiveActiveKeyId.value !== null) {
    return cards.value.filter(c => c.api_key_id === effectiveActiveKeyId.value);
  }
  return cards.value;
});

watch(selectedKeyFilter, () => {
  selectedFilterModel.value = 'all';
});

// 供前端快速切換檢視的模型清單
const availableModels = computed(() => {
  const models = new Set<string>();
  keyFilteredCards.value.forEach(c => models.add(c.model));
  return Array.from(models);
});

// 根據模型過濾器篩選展示卡片
const filteredCards = computed(() => {
  if (selectedFilterModel.value === 'all') {
    return keyFilteredCards.value;
  }
  return keyFilteredCards.value.filter(c => c.model === selectedFilterModel.value);
});

async function deleteSingleError(card: DashboardCard, err: DashboardCard['recent_errors'][number], idx: number) {
  if (err.id !== undefined && err.id !== null) {
    try {
      await fetch(`/api/dashboard/errors/${err.id}`, { method: 'DELETE' });
    } catch (e) {
      console.error('刪除錯誤紀錄失敗:', e);
    }
  }
  card.recent_errors.splice(idx, 1);
}

async function clearCardErrors(card: DashboardCard) {
  try {
    const query = new URLSearchParams({
      api_key_id: String(card.api_key_id),
      model: card.model,
    });
    await fetch(`/api/dashboard/errors?${query.toString()}`, { method: 'DELETE' });
  } catch (e) {
    console.error('清除錯誤紀錄失敗:', e);
  }
  card.recent_errors = [];
}

function formatErrorTime(isoStr?: string): string {
  if (!isoStr) return '';
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleTimeString('zh-TW', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

onMounted(() => {
  fetchDashboard();
  // 5 秒自動輪詢（只在限流分頁輪詢）
  pollTimer = setInterval(() => {
    if (activeTab.value === 'limits') fetchDashboard();
  }, 5000);
});

onUnmounted(() => {
  if (pollTimer) clearInterval(pollTimer);
});

function getProgressPercent(used: number, limit: number | null): number {
  if (!limit) return 0;
  return Math.min(Math.round((used / limit) * 100), 100);
}

function getSourceLabel(w: LimitWindow): string {
  if (w.source === 'user') return '使用者設定';
  if (w.source === 'reference_verified') {
    return w.source_verified_at ? `參考值 (已查證 ${w.source_verified_at})` : '參考值 (已查證)';
  }
  if (w.source === 'reference_unverified') return '參考值 (未驗證)';
  return '未設定';
}
</script>

<template>
  <div class="dashboard-page">
    <!-- P3-07：分頁切換 -->
    <nav class="dash-tabs" role="tablist" aria-label="儀表板分頁">
      <button
        id="dash-tab-limits"
        type="button"
        role="tab"
        :aria-selected="activeTab === 'limits'"
        :class="['dash-tab', { active: activeTab === 'limits' }]"
        @click="activeTab = 'limits'"
      >
        限流監控
      </button>
      <button
        id="dash-tab-usage"
        type="button"
        role="tab"
        :aria-selected="activeTab === 'usage'"
        :class="['dash-tab', { active: activeTab === 'usage' }]"
        @click="activeTab = 'usage'"
      >
        用量分析
      </button>
    </nav>

    <UsageAnalytics v-if="activeTab === 'usage'" />

    <template v-else>
    <!-- 過期偵測提示橫幅 (D-013, T-19, F-12) -->
    <div v-if="referenceMeta?.stale" class="stale-banner" role="alert">
      <span class="stale-icon">⚠️</span>
      <span class="stale-text">
        額度參考資料已逾 {{ referenceMeta.stale_days ?? 30 }} 天未核對，可能與官方現況不符。建議前往 AI Studio 查證並更新。
      </span>
      <a
        href="https://aistudio.google.com/rate-limit"
        target="_blank"
        rel="noopener noreferrer"
        class="stale-link"
      >
        前往 AI Studio 查看 Rate Limits ↗
      </a>
    </div>

    <header class="dash-header">
      <div>
        <div class="title-row">
          <h2>限流與用量監控儀表板</h2>
          <span class="estimate-pill">📌 本機估算 · 5秒輪詢</span>
        </div>
        <p class="subtitle">
          追蹤 RPM、TPM、RPD 額度狀態與付費使用量。數字優先依序取自使用者設定與官方已查證參考檔。
        </p>
      </div>

      <!-- 右側畫面選項：API Key 與模型篩選 -->
      <div class="dash-controls">
        <div v-if="availableKeys.length > 0" class="key-filter-box">
          <label for="dashboard-key-select" class="key-filter-label">顯示 API Key：</label>
          <select
            id="dashboard-key-select"
            v-model="selectedKeyFilter"
            class="key-filter-select"
            aria-label="選擇顯示的 API Key"
          >
            <option value="current">
              ⭐ 目前 API Key{{ currentActiveKeyAlias ? ` (${currentActiveKeyAlias})` : '' }}
            </option>
            <option
              v-for="k in availableKeys"
              :key="k.api_key_id"
              :value="`key:${k.api_key_id}`"
            >
              🔑 {{ k.alias }} ({{ k.provider }}){{ k.is_deleted ? ' [已刪除]' : '' }}
            </option>
            <option value="all">
              📋 顯示全部可用金鑰 ({{ availableKeys.length }})
            </option>
          </select>

          <label class="deleted-toggle-label" title="是否於選項中載入已刪除的歷史金鑰">
            <input
              v-model="includeDeletedKeys"
              type="checkbox"
              @change="fetchDashboard"
            />
            <span>顯示已刪除</span>
          </label>
        </div>

        <!-- 模型快速篩選切換標籤 -->
        <div v-if="availableModels.length > 1" class="model-filter-tabs">
          <button
            :class="['filter-btn', { active: selectedFilterModel === 'all' }]"
            @click="selectedFilterModel = 'all'"
          >
            全部模型 ({{ keyFilteredCards.length }})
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
            <span v-if="card.mode === 'free'" class="tier-tag free">免費模式 (Free Tier)</span>
            <span v-else class="tier-tag paid">付費模式 ({{ card.tier.toUpperCase() }})</span>

            <!-- 當前選擇 / 最近使用模型標記 -->
            <span v-if="card.is_current_active" class="active-badge" title="此為您目前在對話室選擇的模型">
              ⭐ 目前對話模型
            </span>
            <span v-else-if="card.is_recent_used" class="recent-badge" title="此為您最近一次發送請求使用的模型">
              🕒 最近使用模型
            </span>
          </div>

          <div class="model-badge">
            {{ card.model }}
          </div>
        </div>

        <!-- 模式不一致警告 (D-013, T-20) -->
        <div v-if="card.tier_mismatch_warning" class="alert-box mismatch">
          ⚠️ {{ card.tier_mismatch_warning }}
        </div>

        <!-- 警報提示 (若觸發 429) -->
        <div v-if="card.suspected_exhausted.length > 0" class="alert-box exhausted">
          ⚠️ 疑似已觸發 429 額度耗盡：{{ card.suspected_exhausted.join(', ') }} 視窗受限中
        </div>

        <!-- ==================== A. 免費模式視圖 (RPM / TPM / RPD 三視窗) ==================== -->
        <div v-if="card.mode === 'free'" class="free-mode-layout">
          <!-- RPM 進度條 -->
          <div class="window-metric">
            <div class="metric-label">
              <span class="metric-name">
                每分鐘請求數 (RPM)
                <span :class="['source-tag', card.windows.rpm.source]">
                  {{ getSourceLabel(card.windows.rpm) }}
                </span>
              </span>
              <span class="metric-val">
                {{ card.windows.rpm.used }} / {{ card.windows.rpm.limit !== null ? card.windows.rpm.limit : '未設定' }}
                <span v-if="card.windows.rpm.limit !== null">({{ getProgressPercent(card.windows.rpm.used, card.windows.rpm.limit) }}%)</span>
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
              <span class="metric-name">
                每分鐘輸入 Token (TPM)
                <span :class="['source-tag', card.windows.tpm.source]">
                  {{ getSourceLabel(card.windows.tpm) }}
                </span>
              </span>
              <span class="metric-val">
                {{ card.windows.tpm.used.toLocaleString() }} / {{ card.windows.tpm.limit !== null ? card.windows.tpm.limit.toLocaleString() : '未設定' }}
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
              <span class="metric-name">
                每日請求次數 (RPD)
                <span :class="['source-tag', card.windows.rpd.source]">
                  {{ getSourceLabel(card.windows.rpd) }}
                </span>
              </span>
              <span class="metric-val">
                {{ card.windows.rpd.used }} / {{ card.windows.rpd.limit !== null ? card.windows.rpd.limit : '未設定' }}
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

          <!-- 底部資訊與官方查證連結 -->
          <div class="card-footer-info">
            <div class="google-free-disclaimer">
              💡 免費層提示：內容依 Google 條款可能被用於改進服務。
            </div>
            <div class="official-links">
              <a
                v-if="card.view_limits_url"
                :href="card.view_limits_url"
                target="_blank"
                rel="noopener noreferrer"
                class="official-btn"
              >
                AI Studio 額度後台 ↗
              </a>
              <a
                v-if="card.doc_url"
                :href="card.doc_url"
                target="_blank"
                rel="noopener noreferrer"
                class="official-btn"
              >
                官方限流文件 ↗
              </a>
            </div>
          </div>
        </div>

        <!-- ==================== B. 付費模式視圖 (Token、費用、10分鐘支出、軟硬上限進度) ==================== -->
        <div v-else-if="card.mode === 'paid'" class="paid-mode-layout">
          <div class="paid-metrics-grid">
            <!-- 累積 Token 消耗 -->
            <div class="usage-metric-card">
              <span class="um-label">累計使用 Token</span>
              <span class="um-value">{{ card.usage?.tokens.toLocaleString() ?? 0 }}</span>
              <span class="um-sub">本機用量記錄</span>
            </div>

            <!-- 累積估算費用 -->
            <div class="usage-metric-card">
              <span class="um-label">累計估算費用</span>
              <span class="um-value cost">
                <template v-if="card.usage?.usd === null || card.usage?.usd === undefined">
                  價格未知
                </template>
                <template v-else>
                  ${{ card.usage.usd }}{{ card.usage.has_unknown_cost ? ' (部分未知)' : '' }}
                </template>
              </span>
              <span class="um-sub">依單價表估算</span>
            </div>

            <!-- 10 分鐘支出 (Gemini Tier 限額) -->
            <div class="usage-metric-card" v-if="card.usage?.spend_limit_10min_usd">
              <span class="um-label">最近 10 分鐘支出</span>
              <span class="um-value">
                ${{ card.usage.spend_10min_usd }} / ${{ card.usage.spend_limit_10min_usd }}
              </span>
              <span class="um-sub">{{ card.tier.toUpperCase() }} 支出上限 (超過回 429)</span>
            </div>
          </div>

          <!-- 軟/硬上限進度條 (若有設定) -->
          <div v-if="card.usage?.soft_limit_usd || card.usage?.hard_limit_usd" class="limits-progress-box">
            <div v-if="card.usage.soft_limit_usd" class="window-metric">
              <div class="metric-label">
                <span>每月軟上限 (Soft Limit)</span>
                <span class="metric-val">
                  ${{ card.usage.usd }} / ${{ card.usage.soft_limit_usd }} ({{ Math.round((card.usage.soft_limit_progress || 0) * 100) }}%)
                </span>
              </div>
              <div class="progress-bar">
                <div
                  class="bar-fill"
                  :class="(card.usage.soft_limit_progress || 0) >= 0.8 ? 'warning' : 'ok'"
                  :style="{ width: `${Math.min(Math.round((card.usage.soft_limit_progress || 0) * 100), 100)}%` }"
                ></div>
              </div>
            </div>

            <div v-if="card.usage.hard_limit_usd" class="window-metric">
              <div class="metric-label">
                <span>每月硬上限 (Hard Limit - 達標即阻擋)</span>
                <span class="metric-val">
                  ${{ card.usage.usd }} / ${{ card.usage.hard_limit_usd }} ({{ Math.round((card.usage.hard_limit_progress || 0) * 100) }}%)
                </span>
              </div>
              <div class="progress-bar">
                <div
                  class="bar-fill"
                  :class="(card.usage.hard_limit_progress || 0) >= 1.0 ? 'exhausted' : 'ok'"
                  :style="{ width: `${Math.min(Math.round((card.usage.hard_limit_progress || 0) * 100), 100)}%` }"
                ></div>
              </div>
            </div>
          </div>

          <!-- 付費隱私與官方條款 -->
          <div class="paid-privacy-banner">
            🛡️ 付費模式：依供應商付費服務條款，您的提示詞與對話資料不會被用於訓練或改進模型。
          </div>
        </div>

        <!-- 最近錯誤列表 -->
        <div v-if="card.recent_errors.length > 0" class="recent-errors-section">
          <div class="errors-header">
            <h4>最近錯誤紀錄 ({{ card.recent_errors.length }})</h4>
            <button
              type="button"
              class="clear-errors-btn"
              title="清除此卡片的所有錯誤紀錄"
              @click="clearCardErrors(card)"
            >
              🗑️ 清除錯誤
            </button>
          </div>
          <div class="errors-scroll-box">
            <div
              class="error-item"
              v-for="(err, idx) in card.recent_errors"
              :key="err.id ?? `${err.at}-${idx}`"
            >
              <div class="error-item-top">
                <span class="error-badge">{{ err.error_code || err.http_status || 'ERROR' }}</span>
                <div class="error-item-actions">
                  <span v-if="err.at" class="error-time">{{ formatErrorTime(err.at) }}</span>
                  <button
                    type="button"
                    class="delete-error-btn"
                    title="刪除此筆錯誤"
                    aria-label="刪除此筆錯誤"
                    @click="deleteSingleError(card, err, idx)"
                  >
                    ✕
                  </button>
                </div>
              </div>
              <div v-if="err.message" class="error-msg">{{ err.message }}</div>
            </div>
          </div>
        </div>
      </div>
    </div>
    </template>
  </div>
</template>

<style scoped>
.dashboard-page {
  padding: 32px 40px;
  max-width: 1320px;
  margin: 0 auto;
}

.dash-tabs {
  display: flex;
  gap: 6px;
  margin-bottom: 20px;
  border-bottom: 1px solid var(--t-border, rgba(255, 255, 255, 0.08));
}

.dash-tab {
  background: transparent;
  border: none;
  border-bottom: 2px solid transparent;
  color: var(--t-text-muted, #94a3b8);
  padding: 8px 16px;
  font-size: 0.9rem;
  font-weight: 600;
  cursor: pointer;
  font-family: inherit;
  margin-bottom: -1px;
}

.dash-tab.active {
  color: var(--t-primary-text, #60a5fa);
  border-bottom-color: var(--t-primary, #3b82f6);
}

.stale-banner {
  background: rgba(245, 158, 11, 0.15);
  border: 1px solid rgba(245, 158, 11, 0.4);
  color: #fbbf24;
  padding: 12px 20px;
  border-radius: 12px;
  margin-bottom: 24px;
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 0.88rem;
  flex-wrap: wrap;
}

.stale-icon {
  font-size: 1.1rem;
}

.stale-text {
  flex: 1;
}

.stale-link {
  color: #f59e0b;
  text-decoration: underline;
  font-weight: 600;
  font-size: 0.82rem;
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

.dash-controls {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 10px;
}

.key-filter-box {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  background: rgba(15, 23, 42, 0.72);
  padding: 6px 12px;
  border-radius: 10px;
  border: 1px solid rgba(255, 255, 255, 0.08);
}

.key-filter-label {
  font-size: 0.78rem;
  color: #94a3b8;
  font-weight: 600;
}

.key-filter-select {
  background: rgba(30, 41, 59, 0.9);
  border: 1px solid rgba(59, 130, 246, 0.35);
  border-radius: 7px;
  color: #f8fafc;
  padding: 4px 10px;
  font-size: 0.8rem;
  font-family: inherit;
  cursor: pointer;
  outline: none;
}

.key-filter-select:focus {
  border-color: #60a5fa;
}

.deleted-toggle-label {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 0.76rem;
  color: #94a3b8;
  cursor: pointer;
  user-select: none;
}

.model-filter-tabs {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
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
  min-width: 0;
  overflow: hidden;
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

.alert-box {
  padding: 10px 14px;
  border-radius: 10px;
  font-size: 0.85rem;
  margin-bottom: 16px;
}

.alert-box.exhausted {
  background: rgba(239, 68, 68, 0.15);
  color: #f87171;
  border: 1px solid rgba(239, 68, 68, 0.3);
}

.alert-box.mismatch {
  background: rgba(245, 158, 11, 0.15);
  color: #fbbf24;
  border: 1px solid rgba(245, 158, 11, 0.35);
}

/* 來源標籤樣式 (D-013, F-12) */
.source-tag {
  font-size: 0.7rem;
  padding: 1px 6px;
  border-radius: 4px;
  font-weight: 600;
  margin-left: 8px;
}

.source-tag.user {
  background: rgba(59, 130, 246, 0.18);
  color: #60a5fa;
  border: 1px solid rgba(59, 130, 246, 0.35);
}

.source-tag.reference_verified {
  background: rgba(16, 185, 129, 0.15);
  color: #34d399;
  border: 1px solid rgba(16, 185, 129, 0.3);
}

.source-tag.reference_unverified {
  background: rgba(245, 158, 11, 0.15);
  color: #fbbf24;
  border: 1px solid rgba(245, 158, 11, 0.3);
}

.source-tag.none {
  background: rgba(100, 116, 139, 0.15);
  color: #94a3b8;
  border: 1px solid rgba(100, 116, 139, 0.25);
}

/* 指標與進度條 */
.window-metric {
  margin-bottom: 16px;
}

.metric-label {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 0.84rem;
  color: #94a3b8;
  margin-bottom: 6px;
}

.metric-name {
  display: flex;
  align-items: center;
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

.bar-fill.reference_only {
  background: linear-gradient(90deg, #38bdf8, #0284c7);
  opacity: 0.75;
}

.bar-fill.unconfigured {
  background: #334155;
}

.reset-time {
  font-size: 0.72rem;
  color: #64748b;
  margin-top: 5px;
}

.card-footer-info {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
  flex-wrap: wrap;
  gap: 12px;
}

.google-free-disclaimer {
  font-size: 0.75rem;
  color: #fbbf24;
  background: rgba(245, 158, 11, 0.08);
  border: 1px solid rgba(245, 158, 11, 0.2);
  padding: 5px 10px;
  border-radius: 6px;
}

.official-links {
  display: flex;
  gap: 8px;
}

.official-btn {
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid rgba(255, 255, 255, 0.12);
  color: #94a3b8;
  font-size: 0.74rem;
  padding: 4px 10px;
  border-radius: 6px;
  text-decoration: none;
  transition: all 0.2s;
}

.official-btn:hover {
  background: rgba(255, 255, 255, 0.1);
  color: #f8fafc;
}

/* 付費模式網格視圖 */
.paid-metrics-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 14px;
  margin-bottom: 18px;
}

.usage-metric-card {
  background: rgba(15, 23, 42, 0.6);
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 12px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
}

.um-label {
  font-size: 0.78rem;
  color: #94a3b8;
  margin-bottom: 4px;
}

.um-value {
  font-size: 1.3rem;
  font-weight: 700;
  color: #f8fafc;
  font-family: var(--font-mono);
}

.um-value.cost {
  color: #34d399;
}

.um-sub {
  font-size: 0.7rem;
  color: #64748b;
  margin-top: 4px;
}

.limits-progress-box {
  background: rgba(15, 23, 42, 0.45);
  border: 1px solid rgba(255, 255, 255, 0.06);
  border-radius: 12px;
  padding: 14px 16px;
  margin-bottom: 16px;
}

.paid-privacy-banner {
  background: rgba(59, 130, 246, 0.1);
  border: 1px solid rgba(59, 130, 246, 0.25);
  color: #93c5fd;
  padding: 10px 14px;
  border-radius: 8px;
  font-size: 0.8rem;
  line-height: 1.45;
}

.recent-errors-section {
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
  width: 100%;
  max-width: 100%;
  box-sizing: border-box;
}

.errors-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
  gap: 8px;
}

.recent-errors-section h4 {
  font-size: 0.8rem;
  margin: 0;
  color: #94a3b8;
  text-transform: uppercase;
  letter-spacing: 0.03em;
}

.clear-errors-btn {
  padding: 3px 9px;
  border-radius: 6px;
  border: 1px solid rgba(239, 68, 68, 0.3);
  background: rgba(239, 68, 68, 0.12);
  color: #fca5a5;
  font-size: 0.72rem;
  font-weight: 600;
  font-family: inherit;
  cursor: pointer;
  transition: all 0.16s ease;
}

.clear-errors-btn:hover {
  background: rgba(239, 68, 68, 0.25);
  color: #ffffff;
}

.errors-scroll-box {
  width: 100%;
  max-width: 100%;
  max-height: 120px;
  overflow-y: auto;
  overflow-x: hidden;
  padding-right: 4px;
  box-sizing: border-box;
}

.error-item {
  background: rgba(15, 23, 42, 0.55);
  border: 1px solid rgba(239, 68, 68, 0.2);
  border-radius: 8px;
  padding: 7px 10px;
  margin-bottom: 6px;
  width: 100%;
  max-width: 100%;
  box-sizing: border-box;
}

.error-item:last-child {
  margin-bottom: 0;
}

.error-item-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.error-item-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}

.error-time {
  font-size: 0.7rem;
  color: #64748b;
  font-family: var(--font-mono);
}

.delete-error-btn {
  width: 20px;
  height: 20px;
  border-radius: 5px;
  border: 1px solid rgba(255, 255, 255, 0.08);
  background: rgba(255, 255, 255, 0.04);
  color: #94a3b8;
  font-size: 0.72rem;
  line-height: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}

.delete-error-btn:hover {
  background: rgba(239, 68, 68, 0.22);
  border-color: rgba(239, 68, 68, 0.4);
  color: #fca5a5;
}

.error-badge {
  background: rgba(239, 68, 68, 0.2);
  color: #f87171;
  padding: 2px 7px;
  border-radius: 4px;
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 600;
}

.error-msg {
  margin-top: 5px;
  font-size: 0.76rem;
  line-height: 1.45;
  color: #cbd5e1;
  white-space: pre-wrap;
  word-break: break-word;
  overflow-wrap: anywhere;
  max-width: 100%;
  max-height: 68px;
  overflow-y: auto;
}

.loading-state, .empty-state {
  text-align: center;
  padding: 60px 20px;
  color: #64748b;
  font-size: 0.95rem;
}
</style>
