<script setup lang="ts">
import { computed } from 'vue';
import {
  BarChart3,
  AlertTriangle,
  Info,
  Loader2,
  ShieldAlert,
  Play,
  RefreshCw,
} from 'lucide-vue-next';
import {
  WARNING_CODE_MESSAGES,
  formatMissingField,
  getErrorTitle,
  getFriendlyErrorMessage,
  type AttachmentItem,
  type EstimateResponse,
  type StructuredErrorPayload,
} from '../../api/attachments';

const props = withDefaults(
  defineProps<{
    attachment: AttachmentItem | null;
    estimate: EstimateResponse | null;
    loading?: boolean;
    actionLabel?: string;
    actionParams?: Record<string, string>;
    billingMode?: 'free' | 'paid' | string;
    keyAlias?: string;
    modelName?: string;
    stale?: boolean;
    error?: StructuredErrorPayload | null;
    submitting?: boolean;
  }>(),
  {
    loading: false,
    actionLabel: '',
    actionParams: undefined,
    billingMode: 'free',
    keyAlias: '',
    modelName: '',
    stale: false,
    error: null,
    submitting: false,
  }
);

const emit = defineEmits<{
  (e: 'confirm', estimate: EstimateResponse): void;
  (e: 'cancel'): void;
  (e: 'recalculate'): void;
}>();

const isScannedSuspected = computed(() => Boolean(props.attachment?.analysis?.is_scanned_suspected));

const isPriceUnknown = computed(() => {
  if (!props.estimate) return false;
  return (
    props.estimate.cost.usd_low === null ||
    props.estimate.cost.usd_high === null ||
    props.estimate.cost.reason === 'price_unknown'
  );
});

// D-034：長上下文階梯價（套用時必須按下同意才會執行）
const tieredCost = computed(() => {
  const t = props.estimate?.cost?.tiered;
  return t && t.applies ? t : null;
});

const hasFreeTierNotice = computed(() => {
  if (props.billingMode === 'free') return true;
  return Boolean(props.estimate?.warnings.includes('FREE_TIER_DATA_POLICY'));
});

const hasVerifiedRateLimitHint = computed(() => {
  return props.estimate?.rate_limit_hint?.confidence === 'verified';
});

const rateLimitSourceLabel = computed(() => {
  const src = props.estimate?.rate_limit_hint?.source;
  if (src === 'user') return '使用者設定';
  if (src === 'reference' || src === 'reference_verified') return '官方參考值 [已查證]';
  return '未設定';
});

const strategySummaryText = computed(() => {
  if (!props.estimate) return '';
  if (props.estimate.strategy === 'map_reduce') {
    return `Map ${props.estimate.calls.map} 塊 + Reduce ${props.estimate.calls.reduce} 次｜共 ${props.estimate.chunk_count} 塊`;
  }
  if (props.estimate.strategy === 'map_only') {
    return `Map-only 逐塊串接，無 Reduce｜塊重疊為 0，共 ${props.estimate.chunk_count} 塊`;
  }
  if (props.estimate.retrieval?.used) {
    return `單次呼叫（只送出檢索到的 ${props.estimate.retrieval.passage_count} 段）`;
  }
  return '單次呼叫（僅送出前段或短文件）';
});

/** P3-02：檢索段落頁碼（不含原文，#22），相同頁碼合併顯示 */
const retrievalInfo = computed(() => {
  const r = props.estimate?.retrieval;
  if (!r || !r.used) return null;
  const labels: string[] = [];
  for (const p of r.passages || []) {
    const label = p.page_start === p.page_end ? `${p.page_start}` : `${p.page_start}-${p.page_end}`;
    if (!labels.includes(label)) labels.push(label);
  }
  return {
    count: r.passage_count,
    total: r.index_passages,
    pagesText: labels.join('、'),
    model: r.embedding_model || '本機模型',
  };
});

const displayActionParams = computed(() => {
  if (!props.actionParams) return '';
  const entries = Object.entries(props.actionParams).filter(([, v]) => v && v.trim().length > 0);
  if (entries.length === 0) return '';
  return entries.map(([k, v]) => (k === 'target_language' ? `目標：${v}` : `${v}`)).join('・');
});

const errorPhaseText = computed(() => {
  const err = props.error;
  if (!err || !err.phase) return '未提供';
  if (err.index != null) return `${err.phase}（第 ${err.index} 塊）`;
  return err.phase;
});

const errorRetryAfterText = computed(() => {
  const err = props.error;
  if (!err || err.retry_after_seconds === null || err.retry_after_seconds === undefined) {
    return '未提供';
  }
  return `${err.retry_after_seconds} 秒`;
});

const errorHttpStatusText = computed(() => {
  const err = props.error;
  if (!err || err.http_status === null || err.http_status === undefined) return '未提供';
  return `HTTP ${err.http_status}`;
});

function formatUsd(val: number): string {
  return `$${val.toFixed(4)}`;
}
</script>

<template>
  <div class="pdf-estimate-wrapper">
    <!-- 掃描疑似檔：嚴格不渲染預估確認卡與任何「確認送出」按鈕 -->
    <div
      v-if="attachment && isScannedSuspected"
      class="scanned-estimate-blocked"
      data-testid="estimate-scanned-blocked"
      role="alert"
    >
      <AlertTriangle :size="16" />
      <span>
        偵測為掃描疑似檔案（{{
          attachment.analysis?.scan_note ||
          '每頁平均文字低於門檻，可能是掃描檔；可先執行 OCR 文字辨識'
        }}），OCR 完成前系統已禁止估算與呼叫模型。
      </span>
    </div>

    <!-- 預估載入中 -->
    <div
      v-else-if="loading"
      class="estimate-loading-card"
      data-testid="estimate-loading"
      role="status"
    >
      <Loader2 :size="16" class="spin-icon" />
      <span>正在依目前模型與金鑰計算切塊與預估消耗（不呼叫 AI 模型）…</span>
    </div>

    <!-- 預估確認卡本體（非掃描檔且有預估資料時才渲染） -->
    <section
      v-else-if="attachment && estimate && !isScannedSuspected"
      class="pdf-estimate-card"
      data-testid="pdf-estimate-card"
    >
      <header class="estimate-header">
        <div class="estimate-title">
          <BarChart3 :size="17" class="title-icon" />
          <strong>
            執行前預估確認 — {{ actionLabel || estimate.action_id }}
            <template v-if="displayActionParams">（{{ displayActionParams }}）</template>
          </strong>
          <span class="strategy-pill">strategy: {{ estimate.strategy }}</span>
        </div>
        <div class="estimate-context">
          <span>
            使用金鑰：{{ keyAlias || '未指定' }}
            ({{ billingMode === 'paid' ? '付費 paid' : '免費層 free' }})
          </span>
          <span>｜</span>
          <span>模型：<code>{{ modelName || '未指定' }}</code></span>
        </div>
      </header>

      <!-- D-042：文件含 OCR 文字時提醒可能有辨識錯誤 -->
      <p
        v-if="(attachment.analysis?.ocr_done_pages ?? 0) > 0"
        class="estimate-ocr-note"
        data-testid="estimate-ocr-note"
      >
        含 OCR 文字（{{ attachment.analysis?.ocr_done_pages }} 頁），可能有辨識錯誤；結果中的數字與專有名詞請對照原檔。
      </p>

      <div class="estimate-metrics">
        <div class="metric-row">
          <span class="metric-label">文件規模</span>
          <span class="metric-value">
            {{ attachment.analysis?.page_count ?? 0 }} 頁 ・
            {{ (attachment.analysis?.char_count ?? 0).toLocaleString() }} 字 ・ 文件本身約
            <strong>~{{ estimate.tokens.document.toLocaleString() }}</strong> tokens
          </span>
        </div>

        <div class="metric-row">
          <span class="metric-label">預計呼叫次數</span>
          <span class="metric-value">
            <strong>{{ estimate.calls.total }} 次</strong>（{{ strategySummaryText }}）
          </span>
        </div>

        <div class="metric-row">
          <span class="metric-label">預估總輸入</span>
          <span class="metric-value mono">
            ~{{ estimate.tokens.input_low.toLocaleString() }} ~ ~{{
              estimate.tokens.input_high.toLocaleString()
            }}
            tokens
            <span v-if="estimate.tokens.is_estimated" class="est-tag">(本機預估)</span>
          </span>
        </div>

        <div class="metric-row">
          <span class="metric-label">預估總輸出</span>
          <span class="metric-value mono">
            ~{{ estimate.tokens.output_low.toLocaleString() }} ~ ~{{
              estimate.tokens.output_high.toLocaleString()
            }}
            tokens
            <span v-if="estimate.tokens.is_estimated" class="est-tag">(本機預估)</span>
          </span>
        </div>

        <div class="metric-row" data-testid="estimate-cost-row">
          <span class="metric-label">費用預估</span>
          <span v-if="isPriceUnknown" class="metric-value price-unknown">
            <strong>價格未知</strong>（尚無此模型單價資料，無法估算美元金額）
          </span>
          <span v-else class="metric-value mono">
            ~{{ formatUsd(estimate.cost.usd_low!) }} ~ ~{{ formatUsd(estimate.cost.usd_high!) }}
            USD（本機估算，實際以帳單為準<template v-if="tieredCost">，已套用階梯價</template>）
          </span>
        </div>
      </div>

      <!-- P3-02：長文件問答只送出檢索段落 -->
      <div v-if="retrievalInfo" class="retrieval-notice" data-testid="estimate-retrieval-notice">
        將送出 <strong>{{ retrievalInfo.count }}</strong> 段（第 {{ retrievalInfo.pagesText }} 頁），
        從全文 {{ retrievalInfo.total }} 段中依問題相關度挑選；其餘內容不會送給模型。
        <span class="retrieval-model">檢索模型：{{ retrievalInfo.model }}（本機執行）</span>
      </div>

      <!-- D-034：長上下文階梯價說明（金額變化與差額） -->
      <div v-if="tieredCost" class="tier-notice" data-testid="tiered-pricing-notice">
        <div class="tier-notice-title">
          <ShieldAlert :size="15" />
          <strong>會套用長上下文階梯價</strong>
        </div>
        <ul class="tier-notice-list">
          <li>
            共 {{ tieredCost.tier_calls }} 次呼叫的輸入超過
            {{ tieredCost.threshold_tokens.toLocaleString() }} Tokens 門檻，該次輸入與輸出皆改用階梯單價
          </li>
          <li>
            輸入單價 {{ formatUsd(tieredCost.base_input_price_per_m) }} →
            <strong>{{ formatUsd(tieredCost.tier_input_price_per_m) }}</strong>／1M；
            輸出單價 {{ formatUsd(tieredCost.base_output_price_per_m) }} →
            <strong>{{ formatUsd(tieredCost.tier_output_price_per_m) }}</strong>／1M
          </li>
          <li data-testid="tiered-pricing-diff">
            基本價約 {{ formatUsd(tieredCost.base_usd_low) }} ~ {{ formatUsd(tieredCost.base_usd_high) }}，
            套用後多 <strong>{{ formatUsd(tieredCost.extra_usd_low) }} ~ {{ formatUsd(tieredCost.extra_usd_high) }}</strong>
          </li>
        </ul>
      </div>

      <!-- 價格未知提示（付費 Key 或 price_unknown 時） -->
      <div
        v-if="isPriceUnknown && billingMode === 'paid'"
        class="info-notice"
        data-testid="price-unknown-notice"
      >
        <Info :size="15" />
        <span>
          若此金鑰未開啟「允許未知價格模型」，送出時將被系統阻擋 (PRICE_UNKNOWN)。
        </span>
      </div>

      <!-- 免費 Key 限流參考區塊（#17：只引用 verified 參考值；unverified/unknown 不用於判斷） -->
      <div
        v-if="billingMode === 'free' || estimate.rate_limit_hint"
        class="rate-limit-box"
        data-testid="rate-limit-hint-box"
      >
        <template v-if="hasVerifiedRateLimitHint && estimate.rate_limit_hint">
          <div class="rl-title">
            免費層額度參考（來源：{{ rateLimitSourceLabel }} ・
            {{ estimate.rate_limit_hint.note || '本機估算；以上游回應為準' }}）
          </div>
          <div class="rl-detail">
            本次約耗用 {{ estimate.calls.total }} 次請求 ｜ 參考上限：
            <template v-if="estimate.rate_limit_hint.rpm != null">
              RPM {{ estimate.rate_limit_hint.rpm }}
            </template>
            <template v-if="estimate.rate_limit_hint.tpm != null">
              / TPM {{ estimate.rate_limit_hint.tpm.toLocaleString() }}
            </template>
            <template v-if="estimate.rate_limit_hint.rpd != null">
              / RPD {{ estimate.rate_limit_hint.rpd }}
            </template>
          </div>
        </template>
        <template v-else>
          <div class="rl-detail">
            限流參考：未設定或未經查證，請留意供應商請求上限（本機不以此數值阻擋）。
          </div>
        </template>
      </div>

      <!-- 警示清單（免費層隱私 Q22、Map-Reduce 倍數、翻譯輸出量大、軟上限） -->
      <div class="warnings-box">
        <div class="warnings-title">
          <AlertTriangle :size="14" />
          <strong>注意事項與提醒</strong>
        </div>
        <ul class="warnings-list">
          <li v-if="hasFreeTierNotice" data-testid="free-tier-notice">
            {{ WARNING_CODE_MESSAGES.FREE_TIER_DATA_POLICY }}
          </li>
          <li v-if="estimate.strategy === 'map_reduce' || estimate.warnings.includes('MAP_REDUCE_OVERHEAD')">
            {{ WARNING_CODE_MESSAGES.MAP_REDUCE_OVERHEAD }}
          </li>
          <li v-if="estimate.strategy === 'map_only'">
            全文翻譯的輸出量與原文相近，費用與耗時約為摘要的數倍（重疊為 0，無 Reduce）。
          </li>
          <li v-if="estimate.warnings.includes('TIERED_PRICING')">
            {{ WARNING_CODE_MESSAGES.TIERED_PRICING }}
          </li>
          <li v-if="estimate.warnings.includes('NEAR_SOFT_LIMIT')">
            {{ WARNING_CODE_MESSAGES.NEAR_SOFT_LIMIT }}
          </li>
          <li>抽取文字順序可能不準（不還原複雜表格／多欄版面）。</li>
        </ul>
      </div>

      <!-- 預估過期提示條 -->
      <div v-if="stale" class="stale-banner" data-testid="estimate-stale-banner" role="status">
        <AlertTriangle :size="15" />
        <span>設定已變更，請重新計算預估後再送出。</span>
      </div>

      <footer class="estimate-actions">
        <button
          type="button"
          class="btn-secondary"
          data-testid="cancel-estimate-btn"
          :disabled="submitting"
          @click="emit('cancel')"
        >
          取消 / 重選功能
        </button>

        <button
          v-if="stale"
          type="button"
          class="btn-recalc"
          data-testid="recalculate-estimate-btn"
          :disabled="submitting"
          @click="emit('recalculate')"
        >
          <RefreshCw :size="14" /> 重新計算預估
        </button>

        <button
          v-else
          type="button"
          class="btn-primary"
          data-testid="confirm-run-btn"
          :disabled="submitting"
          @click="emit('confirm', estimate)"
        >
          <Play :size="14" />
          {{
            submitting
              ? '送出中…'
              : tieredCost
                ? '同意階梯價並執行'
                : estimate.requires_confirmation
                  ? '確認送出執行'
                  : '送出執行'
          }}
        </button>
      </footer>
    </section>

    <!-- 結構化錯誤完整顯示區塊（硬性規範 #16：缺欄一律顯示「未提供」，絕不省略） -->
    <section
      v-if="error"
      class="structured-error-card"
      data-testid="structured-error-card"
      role="alert"
    >
      <div class="structured-error-header">
        <div class="err-heading">
          <ShieldAlert :size="17" />
          <strong>{{ getErrorTitle(error.code) }} — 請求未完成</strong>
        </div>
        <button
          v-if="error.code === 'ESTIMATE_STALE' || error.code === 'ESTIMATE_NOT_CONFIRMED'"
          type="button"
          class="btn-recalc small"
          data-testid="error-recalculate-btn"
          @click="emit('recalculate')"
        >
          <RefreshCw :size="13" /> 重新計算預估
        </button>
      </div>

      <p class="err-friendly-summary">
        {{ getFriendlyErrorMessage(error.code, error.message) }}
      </p>

      <dl class="error-fields-grid">
        <div class="err-field">
          <dt>狀態碼</dt>
          <dd>{{ errorHttpStatusText }}</dd>
        </div>
        <div class="err-field">
          <dt>錯誤分類</dt>
          <dd class="mono">{{ formatMissingField(error.code) }}</dd>
        </div>
        <div class="err-field">
          <dt>供應商</dt>
          <dd>{{ formatMissingField(error.provider) }}</dd>
        </div>
        <div class="err-field">
          <dt>模型</dt>
          <dd class="mono">{{ formatMissingField(error.model) }}</dd>
        </div>
        <div class="err-field">
          <dt>金鑰別名</dt>
          <dd>{{ formatMissingField(error.api_key_alias) }}</dd>
        </div>
        <div class="err-field">
          <dt>失敗階段</dt>
          <dd>{{ errorPhaseText }}</dd>
        </div>
        <div class="err-field full-span">
          <dt>說明</dt>
          <dd>{{ formatMissingField(error.message) }}</dd>
        </div>
        <div class="err-field">
          <dt>建議等待時間</dt>
          <dd>{{ errorRetryAfterText }}</dd>
        </div>
        <div class="err-field">
          <dt>可能耗盡視窗</dt>
          <dd>{{ formatMissingField(error.suspected_windows) }}</dd>
        </div>
        <div class="err-field full-span">
          <dt>已遮罩訊息</dt>
          <dd class="upstream-code-box">{{ formatMissingField(error.upstream_message) }}</dd>
        </div>
      </dl>
    </section>
  </div>
</template>

<style scoped>
.pdf-estimate-wrapper {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.scanned-estimate-blocked {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  border-radius: var(--radius-md);
  background: var(--t-err-bg);
  border: 1px solid var(--t-err-border);
  color: var(--t-err-fg);
  font-size: 0.83rem;
}

.estimate-loading-card {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 14px 16px;
  border-radius: var(--radius-md);
  background: var(--t-surface);
  border: 1px solid var(--t-border-strong);
  color: var(--t-text-muted);
  font-size: 0.85rem;
}

.spin-icon {
  color: var(--t-stream);
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.pdf-estimate-card {
  background: var(--t-pop-bg-alt);
  border: 1px solid var(--t-border-strong);
  border-radius: var(--radius-md);
  padding: 14px 16px;
  box-shadow: var(--t-shadow-card);
  display: flex;
  flex-direction: column;
  gap: 12px;
  color: var(--t-text);
}

.estimate-header {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--t-border);
}

.estimate-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 0.92rem;
}

.title-icon {
  color: var(--t-primary);
}

.strategy-pill {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  padding: 2px 8px;
  border-radius: var(--radius-full);
  background: var(--t-badge-stable-bg);
  color: var(--t-badge-stable-fg);
}

.estimate-ocr-note {
  margin: 0;
  padding: 6px 10px;
  border-radius: var(--radius-sm);
  background: var(--t-warn-bg);
  border: 1px solid var(--t-warn-border);
  color: var(--t-warn-fg);
  font-size: 0.8rem;
}

.estimate-context {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 0.8rem;
  color: var(--t-text-muted);
}

.estimate-context code {
  font-family: var(--font-mono);
  background: var(--t-inline-code-bg);
  color: var(--t-inline-code-fg);
  padding: 1px 6px;
  border-radius: 4px;
}

.estimate-metrics {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 0.84rem;
}

.metric-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.metric-label {
  color: var(--t-text-muted);
  min-width: 96px;
}

.metric-value {
  color: var(--t-text);
  text-align: right;
  flex: 1;
}

.metric-value.mono {
  font-family: var(--font-mono);
  font-size: 0.82rem;
}

.est-tag {
  color: var(--t-warn-fg);
  font-family: var(--font-sans);
  font-size: 0.76rem;
  margin-left: 4px;
}

.price-unknown {
  color: var(--t-warn-fg);
}

.info-notice {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 11px;
  border-radius: var(--radius-sm);
  background: var(--t-primary-soft);
  border: 1px solid var(--t-border-accent);
  color: var(--t-primary-text);
  font-size: 0.8rem;
}

.rate-limit-box {
  padding: 9px 12px;
  border-radius: var(--radius-sm);
  background: var(--t-surface-2);
  border: 1px solid var(--t-border);
  font-size: 0.8rem;
  color: var(--t-text-muted);
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.rl-title {
  color: var(--t-text);
  font-weight: 600;
}

.retrieval-notice {
  margin-top: 10px;
  padding: 9px 12px;
  border-radius: 10px;
  background: var(--t-primary-soft);
  color: var(--t-text);
  font-size: 0.82rem;
  line-height: 1.55;
}

.retrieval-model {
  display: block;
  font-size: 0.75rem;
  color: var(--t-text-muted);
}

.tier-notice {
  margin-top: 10px;
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--t-warn-bg);
  border: 1px solid var(--t-warn-border);
  color: var(--t-warn-fg);
  font-size: 0.82rem;
}

.tier-notice-title {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 4px;
}

.tier-notice-list {
  margin: 0;
  padding-left: 20px;
}

.warnings-box {
  padding: 9px 12px;
  border-radius: var(--radius-sm);
  background: var(--t-warn-bg);
  border: 1px solid var(--t-warn-border);
  color: var(--t-warn-fg);
  font-size: 0.8rem;
}

.warnings-title {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 4px;
}

.warnings-list {
  padding-left: 18px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.stale-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  background: var(--t-warn-bg);
  border: 1px solid var(--t-warn-border);
  color: var(--t-warn-fg);
  font-size: 0.82rem;
  font-weight: 600;
}

.estimate-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  padding-top: 4px;
}

.btn-secondary,
.btn-primary,
.btn-recalc {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 14px;
  border-radius: var(--radius-sm);
  font-family: inherit;
  font-size: 0.84rem;
  font-weight: 600;
  cursor: pointer;
  transition: opacity 0.15s ease, transform 0.15s ease;
}

.btn-secondary {
  border: 1px solid var(--t-border-strong);
  background: var(--t-surface);
  color: var(--t-text-muted);
}

.btn-secondary:hover:not(:disabled) {
  color: var(--t-text);
  background: var(--t-hover-fill);
}

.btn-primary {
  border: none;
  background: var(--t-primary-grad);
  color: var(--t-on-primary);
  box-shadow: 0 4px 12px -4px var(--t-primary-shadow);
}

.btn-recalc {
  border: 1px solid var(--t-warn-border);
  background: var(--t-warn-bg);
  color: var(--t-warn-fg);
}

.btn-recalc.small {
  padding: 4px 10px;
  font-size: 0.76rem;
}

.btn-secondary:disabled,
.btn-primary:disabled,
.btn-recalc:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.structured-error-card {
  background: var(--t-err-bg);
  border: 1px solid var(--t-err-border);
  border-radius: var(--radius-md);
  padding: 12px 14px;
  color: var(--t-err-fg);
  display: flex;
  flex-direction: column;
  gap: 10px;
  font-size: 0.83rem;
}

.structured-error-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.err-heading {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 0.88rem;
}

.err-friendly-summary {
  line-height: 1.5;
}

.error-fields-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px 14px;
  padding-top: 8px;
  border-top: 1px solid var(--t-err-border);
}

.err-field {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.err-field.full-span {
  grid-column: 1 / -1;
}

.err-field dt {
  font-size: 0.74rem;
  opacity: 0.85;
  font-weight: 600;
}

.err-field dd {
  font-size: 0.82rem;
  color: var(--t-text);
  word-break: break-word;
}

.err-field dd.mono {
  font-family: var(--font-mono);
}

.upstream-code-box {
  font-family: var(--font-mono);
  font-size: 0.78rem;
  background: var(--t-code-bg);
  color: var(--t-code-fg);
  border: 1px solid var(--t-code-border);
  padding: 6px 9px;
  border-radius: var(--radius-sm);
}
</style>
