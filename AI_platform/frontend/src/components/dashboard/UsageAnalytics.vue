<script setup lang="ts">
/**
 * P3-07：儀表板「用量分析」分頁（第三階段模組 B，含依 Key 分帳）。
 * 資料來自 GET /api/dashboard/usage；匯出走 GET /api/dashboard/usage/export。
 * - 費用一律為估算值，以 ~ 標示；is_estimated 的 Token 另外標示「預估」（#8）。
 * - 只顯示金鑰別名與末 4 碼（#6）。
 */
import { ref, computed, onMounted } from 'vue';
import UsageTrendChart from './UsageTrendChart.vue';
import type { UsageSeriesPoint } from './usageTypes';

interface UsageBucket {
  calls: number;
  success: number;
  failed: number;
  aborted: number;
  rate_limited: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_tokens: number;
  actual_tokens: number;
  cost_usd: number;
  unknown_cost_calls: number;
  avg_latency_ms: number | null;
}

interface KeyOption {
  api_key_id: number | null;
  alias: string;
  key_last4: string | null;
  provider: string | null;
  billing_mode: string | null;
  is_deleted: boolean;
}

type KeyRow = KeyOption & UsageBucket;
type ModelRow = { model: string } & UsageBucket;

interface UsageReport {
  timezone: string;
  range: { range: string; start: string; end: string; group_by: string };
  cost_is_estimated: boolean;
  totals: UsageBucket;
  series: Array<UsageSeriesPoint & UsageBucket>;
  by_key: KeyRow[];
  by_model: ModelRow[];
  filter_options: { keys: KeyOption[]; models: string[] };
}

const rangeKey = ref<'7d' | '30d' | '90d' | 'custom'>('7d');
const customStart = ref('');
const customEnd = ref('');
const groupBy = ref<'day' | 'week' | 'month'>('day');
const keyFilter = ref<string>('all');
const modelFilter = ref<string>('all');
const statusFilter = ref<string>('all');
const metric = ref<'tokens' | 'cost' | 'calls'>('tokens');

const report = ref<UsageReport | null>(null);
const loading = ref(false);
const errorMsg = ref('');

function buildParams(): URLSearchParams | null {
  const p = new URLSearchParams({ range: rangeKey.value, group_by: groupBy.value });
  if (rangeKey.value === 'custom') {
    if (!customStart.value || !customEnd.value) {
      errorMsg.value = '請選擇自訂範圍的開始與結束日期。';
      return null;
    }
    p.set('start', customStart.value);
    p.set('end', customEnd.value);
  }
  if (keyFilter.value !== 'all') p.set('api_key_id', keyFilter.value);
  if (modelFilter.value !== 'all') p.set('model', modelFilter.value);
  if (statusFilter.value !== 'all') p.set('status', statusFilter.value);
  return p;
}

async function fetchUsage() {
  errorMsg.value = '';
  const params = buildParams();
  if (!params) return;
  loading.value = true;
  try {
    const res = await fetch(`/api/dashboard/usage?${params.toString()}`);
    if (!res.ok) {
      let message = `讀取用量失敗（HTTP ${res.status}）`;
      try {
        const body = await res.json();
        if (body?.detail?.message) message = body.detail.message;
      } catch {
        // 保留預設訊息
      }
      errorMsg.value = message;
      return;
    }
    report.value = await res.json();
  } catch (err) {
    errorMsg.value = '無法連線到後端，請確認服務已啟動。';
    console.error('讀取用量分析失敗:', err);
  } finally {
    loading.value = false;
  }
}

const exportUrl = computed(() => {
  const p = new URLSearchParams({ range: rangeKey.value, group_by: groupBy.value });
  if (rangeKey.value === 'custom') {
    if (customStart.value) p.set('start', customStart.value);
    if (customEnd.value) p.set('end', customEnd.value);
  }
  if (keyFilter.value !== 'all') p.set('api_key_id', keyFilter.value);
  if (modelFilter.value !== 'all') p.set('model', modelFilter.value);
  if (statusFilter.value !== 'all') p.set('status', statusFilter.value);
  return `/api/dashboard/usage/export?${p.toString()}`;
});

const canExport = computed(
  () => rangeKey.value !== 'custom' || (!!customStart.value && !!customEnd.value),
);

const keyOptions = computed(() => report.value?.filter_options.keys ?? []);
const modelOptions = computed(() => report.value?.filter_options.models ?? []);
const totals = computed(() => report.value?.totals ?? null);
const hasData = computed(() => (totals.value?.calls ?? 0) > 0);

function onRangeChange() {
  if (rangeKey.value !== 'custom') fetchUsage();
}

function fmtInt(n: number | null | undefined): string {
  return Number(n ?? 0).toLocaleString('en-US');
}

function fmtUsd(n: number | null | undefined): string {
  return `~$${Number(n ?? 0).toFixed(4)}`;
}

function keyLabel(k: KeyOption): string {
  const tail = k.key_last4 ? ` ****${k.key_last4}` : '';
  const deleted = k.is_deleted ? ' [已刪除]' : '';
  return `${k.alias}${tail}${deleted}`;
}

onMounted(fetchUsage);

defineExpose({ fetchUsage });
</script>

<template>
  <section class="usage-analytics">
    <div class="ua-controls">
      <label class="ua-field">
        <span>期間</span>
        <select id="usage-range" v-model="rangeKey" @change="onRangeChange">
          <option value="7d">最近 7 天</option>
          <option value="30d">最近 30 天</option>
          <option value="90d">最近 90 天</option>
          <option value="custom">自訂</option>
        </select>
      </label>
      <template v-if="rangeKey === 'custom'">
        <label class="ua-field">
          <span>開始</span>
          <input id="usage-start" v-model="customStart" type="date" />
        </label>
        <label class="ua-field">
          <span>結束</span>
          <input id="usage-end" v-model="customEnd" type="date" />
        </label>
      </template>
      <label class="ua-field">
        <span>分組</span>
        <select id="usage-group-by" v-model="groupBy" @change="fetchUsage">
          <option value="day">每日</option>
          <option value="week">每週</option>
          <option value="month">每月</option>
        </select>
      </label>
      <label class="ua-field">
        <span>金鑰</span>
        <select id="usage-key" v-model="keyFilter" @change="fetchUsage">
          <option value="all">全部金鑰</option>
          <option v-for="k in keyOptions" :key="String(k.api_key_id)" :value="String(k.api_key_id)">
            {{ keyLabel(k) }}
          </option>
        </select>
      </label>
      <label class="ua-field">
        <span>模型</span>
        <select id="usage-model" v-model="modelFilter" @change="fetchUsage">
          <option value="all">全部模型</option>
          <option v-for="m in modelOptions" :key="m" :value="m">{{ m }}</option>
        </select>
      </label>
      <label class="ua-field">
        <span>狀態</span>
        <select id="usage-status" v-model="statusFilter" @change="fetchUsage">
          <option value="all">全部</option>
          <option value="success">成功</option>
          <option value="failed">失敗</option>
          <option value="aborted">中斷</option>
        </select>
      </label>
      <div class="ua-actions">
        <button class="ua-btn" type="button" :disabled="loading" @click="fetchUsage">
          {{ loading ? '讀取中…' : '重新整理' }}
        </button>
        <a
          v-if="canExport"
          class="ua-btn ua-export"
          :href="exportUrl"
          download
          title="匯出 CSV（只含金鑰別名與末 4 碼）"
        >匯出 CSV</a>
      </div>
    </div>

    <div v-if="errorMsg" class="ua-error" role="alert">{{ errorMsg }}</div>

    <div v-if="report" class="ua-note">
      {{ report.range.start }} ~ {{ report.range.end }}（{{ report.timezone }} 分日）· 費用為依單價計算的估算值 ·
      「預估」Token 為本機估算（非 API 回傳）
    </div>

    <div v-if="loading && !report" class="ua-empty">正在載入用量資料…</div>

    <template v-else-if="report && totals">
      <div class="ua-tiles">
        <div class="ua-tile">
          <div class="ua-tile-label">呼叫次數</div>
          <div class="ua-tile-value" data-testid="tile-calls">{{ fmtInt(totals.calls) }}</div>
          <div class="ua-tile-sub">成功 {{ fmtInt(totals.success) }} · 失敗 {{ fmtInt(totals.failed) }} · 中斷 {{ fmtInt(totals.aborted) }}</div>
        </div>
        <div class="ua-tile">
          <div class="ua-tile-label">總 Token</div>
          <div class="ua-tile-value" data-testid="tile-tokens">{{ fmtInt(totals.total_tokens) }}</div>
          <div class="ua-tile-sub">
            輸入 {{ fmtInt(totals.input_tokens) }} · 輸出 {{ fmtInt(totals.output_tokens) }}
            <span v-if="totals.estimated_tokens > 0" class="ua-est" data-testid="tile-estimated">
              · 其中預估 ~{{ fmtInt(totals.estimated_tokens) }}
            </span>
          </div>
        </div>
        <div class="ua-tile">
          <div class="ua-tile-label">估算費用</div>
          <div class="ua-tile-value" data-testid="tile-cost">{{ fmtUsd(totals.cost_usd) }}</div>
          <div class="ua-tile-sub">
            <span v-if="totals.unknown_cost_calls > 0" class="ua-warn" data-testid="tile-unknown-cost">
              {{ totals.unknown_cost_calls }} 次單價未知，未計入
            </span>
            <span v-else>USD</span>
          </div>
        </div>
        <div class="ua-tile">
          <div class="ua-tile-label">429 次數</div>
          <div class="ua-tile-value" data-testid="tile-429">{{ fmtInt(totals.rate_limited) }}</div>
          <div class="ua-tile-sub">
            平均延遲 {{ totals.avg_latency_ms !== null ? `${fmtInt(totals.avg_latency_ms)} ms` : '未提供' }}
          </div>
        </div>
      </div>

      <div v-if="!hasData" class="ua-empty" data-testid="usage-empty">這段期間沒有用量紀錄。</div>

      <template v-else>
        <div class="ua-card">
          <div class="ua-card-head">
            <h3>趨勢</h3>
            <div class="ua-seg" role="tablist">
              <button
                v-for="m in (['tokens', 'cost', 'calls'] as const)"
                :key="m"
                type="button"
                :class="['ua-seg-btn', { active: metric === m }]"
                @click="metric = m"
              >
                {{ m === 'tokens' ? 'Token' : m === 'cost' ? '費用' : '次數' }}
              </button>
            </div>
          </div>
          <UsageTrendChart :series="report.series" :metric="metric" />
        </div>

        <div class="ua-card">
          <h3>依金鑰分帳</h3>
          <table class="ua-table" data-testid="by-key-table">
            <thead>
              <tr>
                <th>金鑰</th><th>供應商</th><th class="num">次數</th><th class="num">Token</th>
                <th class="num">估算費用</th><th class="num">失敗</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="k in report.by_key" :key="String(k.api_key_id)">
                <td>
                  {{ k.alias }}
                  <span v-if="k.key_last4" class="ua-last4">****{{ k.key_last4 }}</span>
                  <span v-if="k.is_deleted" class="ua-deleted">已刪除</span>
                </td>
                <td>{{ k.provider || '—' }}</td>
                <td class="num">{{ fmtInt(k.calls) }}</td>
                <td class="num">
                  {{ fmtInt(k.total_tokens) }}
                  <span v-if="k.estimated_tokens > 0" class="ua-est">（預估 ~{{ fmtInt(k.estimated_tokens) }}）</span>
                </td>
                <td class="num">
                  {{ fmtUsd(k.cost_usd) }}
                  <span v-if="k.unknown_cost_calls > 0" class="ua-warn">＋{{ k.unknown_cost_calls }} 次未知</span>
                </td>
                <td class="num">{{ fmtInt(k.failed) }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="ua-card">
          <h3>依模型</h3>
          <table class="ua-table" data-testid="by-model-table">
            <thead>
              <tr><th>模型</th><th class="num">次數</th><th class="num">Token</th><th class="num">估算費用</th></tr>
            </thead>
            <tbody>
              <tr v-for="m in report.by_model" :key="m.model">
                <td>{{ m.model }}</td>
                <td class="num">{{ fmtInt(m.calls) }}</td>
                <td class="num">
                  {{ fmtInt(m.total_tokens) }}
                  <span v-if="m.estimated_tokens > 0" class="ua-est">（預估 ~{{ fmtInt(m.estimated_tokens) }}）</span>
                </td>
                <td class="num">{{ fmtUsd(m.cost_usd) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
    </template>
  </section>
</template>

<style scoped>
.usage-analytics { display: flex; flex-direction: column; gap: 18px; }
.ua-controls {
  display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end;
  background: var(--t-surface, rgba(15, 23, 42, 0.72));
  border: 1px solid var(--t-border, rgba(255, 255, 255, 0.08));
  border-radius: 12px; padding: 12px 16px;
}
.ua-field { display: flex; flex-direction: column; gap: 4px; font-size: 0.78rem; color: var(--t-text-muted, #94a3b8); font-weight: 600; }
.ua-field select, .ua-field input {
  background: var(--t-input-bg, rgba(30, 41, 59, 0.9));
  border: 1px solid var(--t-border-strong, rgba(59, 130, 246, 0.35));
  border-radius: 7px; color: var(--t-text, #f8fafc);
  padding: 5px 10px; font-size: 0.82rem; font-family: inherit;
}
.ua-actions { display: flex; gap: 8px; margin-left: auto; }
.ua-btn {
  background: var(--t-primary, #3b82f6); color: var(--t-on-primary, #fff); border: none;
  border-radius: 8px; padding: 7px 14px; font-size: 0.82rem; font-weight: 600;
  cursor: pointer; text-decoration: none; font-family: inherit;
}
.ua-btn:disabled { opacity: 0.6; cursor: default; }
.ua-export { background: transparent; color: var(--t-primary-text, #60a5fa); border: 1px solid var(--t-border-accent, rgba(59, 130, 246, 0.45)); }
.ua-error { background: var(--t-err-bg); border: 1px solid var(--t-err-border); color: var(--t-err-fg); padding: 10px 14px; border-radius: 10px; font-size: 0.85rem; }
.ua-note { font-size: 0.78rem; color: var(--t-text-subtle, #64748b); }
.ua-empty { padding: 32px; text-align: center; color: var(--t-text-muted, #94a3b8); }
.ua-tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px; }
.ua-tile, .ua-card {
  background: var(--t-surface, #1e293b); border: 1px solid var(--t-border, rgba(255, 255, 255, 0.08));
  border-radius: 14px; padding: 16px 18px;
}
.ua-tile-label { font-size: 0.78rem; color: var(--t-text-muted, #94a3b8); font-weight: 600; }
.ua-tile-value { font-size: 1.5rem; font-weight: 700; color: var(--t-text, #f8fafc); margin: 4px 0; font-variant-numeric: tabular-nums; }
.ua-tile-sub { font-size: 0.76rem; color: var(--t-text-subtle, #64748b); }
.ua-card h3 { font-size: 1rem; margin: 0 0 12px; color: var(--t-text, #f8fafc); }
.ua-card-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.ua-card-head h3 { margin: 0; }
.ua-seg { display: flex; gap: 4px; background: var(--t-seg-bg, rgba(30, 41, 59, 0.9)); border-radius: 8px; padding: 3px; }
.ua-seg-btn { background: transparent; border: none; color: var(--t-text-muted, #94a3b8); padding: 4px 12px; border-radius: 6px; font-size: 0.8rem; cursor: pointer; font-family: inherit; }
.ua-seg-btn.active { background: var(--t-primary, #3b82f6); color: var(--t-on-primary, #fff); }
.ua-table { width: 100%; border-collapse: collapse; font-size: 0.84rem; }
.ua-table th, .ua-table td { padding: 8px 10px; border-bottom: 1px solid var(--t-border, rgba(255, 255, 255, 0.06)); text-align: left; color: var(--t-text, #e2e8f0); }
.ua-table th { color: var(--t-text-muted, #94a3b8); font-weight: 600; font-size: 0.76rem; }
.ua-table .num { text-align: right; font-variant-numeric: tabular-nums; }
.ua-last4 { margin-left: 6px; font-family: var(--font-mono, monospace); font-size: 0.75rem; color: var(--t-text-subtle, #64748b); }
.ua-deleted { margin-left: 6px; font-size: 0.7rem; padding: 1px 6px; border-radius: 9999px; background: var(--t-err-bg); color: var(--t-err-fg); }
.ua-est { color: var(--t-text-subtle, #64748b); font-size: 0.76rem; }
.ua-warn { color: var(--t-warn-fg); font-size: 0.76rem; }
</style>
