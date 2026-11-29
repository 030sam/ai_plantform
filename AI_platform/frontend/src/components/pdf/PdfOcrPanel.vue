<script setup lang="ts">
/**
 * 掃描檔 OCR 面板（第三階段模組 C，P3-12，D-042）
 * - 預設引擎：本機 Tesseract（免費、不連網，不需確認費用）。
 * - 可選引擎：視覺模型（每頁一次呼叫，必須先預估並按「確認送出」，送出時帶 estimate_digest，#23）。
 * - 執行中可隨時中止（#5）：Tesseract 不寫回任何結果；視覺模型保留已完成（已付費）的頁面。
 * - 不顯示任何 OCR 文字（#22），只顯示頁數、進度與信心值。
 */
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue';
import { FileText, Loader2, Square, RefreshCw, AlertTriangle, Sparkles, Lock } from 'lucide-vue-next';
import {
  fetchOcrStatus,
  estimateOcr,
  runOcr,
  parseApiErrorResponse,
  AttachmentApiError,
  getErrorTitle,
  getFriendlyErrorMessage,
  WARNING_CODE_MESSAGES,
  type AttachmentItem,
  type AttachmentAnalysis,
  type OcrEngine,
  type OcrEstimateResponse,
  type OcrResultStats,
  type OcrStatusResponse,
  type StructuredErrorPayload,
} from '../../api/attachments';

const props = withDefaults(
  defineProps<{
    attachment: AttachmentItem;
    apiKeyId?: number | null;
    model?: string | null;
    baseUrl?: string;
    keyAlias?: string;
    disabled?: boolean;
  }>(),
  {
    apiKeyId: null,
    model: null,
    baseUrl: '',
    keyAlias: '',
    disabled: false,
  }
);

const emit = defineEmits<{
  (e: 'done', payload: { analysis: AttachmentAnalysis; ocr: OcrResultStats | null }): void;
  /** 視覺模型中止或失敗但已保存部分頁面時，請上層重新載入附件分析 */
  (e: 'partial-saved', savedPages: number): void;
  (e: 'running', running: boolean): void;
}>();

type Phase = 'idle' | 'estimating' | 'confirm' | 'running' | 'aborted' | 'error';

const status = ref<OcrStatusResponse | null>(null);
const statusLoading = ref(false);
const engine = ref<OcrEngine>('tesseract');
const phase = ref<Phase>('idle');
const estimate = ref<OcrEstimateResponse | null>(null);
const error = ref<StructuredErrorPayload | null>(null);
const progress = ref<{ index: number; total: number; page: number } | null>(null);
const doneCount = ref(0);
const failedCount = ref(0);
const resultNote = ref('');
let abortController: AbortController | null = null;
let userAborted = false;

const tesseractReady = computed(() => Boolean(status.value?.tesseract?.ready));
const candidatePages = computed(() => props.attachment.analysis?.ocr_candidate_pages ?? 0);
const isBusy = computed(() => phase.value === 'estimating' || phase.value === 'running');
const visionReady = computed(() => Boolean(props.model) && (props.apiKeyId != null || Boolean(props.baseUrl.trim())));
const canStart = computed(() => {
  if (props.disabled || isBusy.value || candidatePages.value <= 0) return false;
  if (engine.value === 'tesseract') return tesseractReady.value;
  return visionReady.value;
});
const progressPercent = computed(() => {
  if (!progress.value || progress.value.total <= 0) return 0;
  return Math.round((doneCount.value / progress.value.total) * 100);
});

function requestBody() {
  if (engine.value === 'tesseract') return { engine: 'tesseract' as const };
  const body: { engine: 'vision'; api_key_id: number | null; model: string | null; base_url?: string } = {
    engine: 'vision',
    api_key_id: props.apiKeyId,
    model: props.model,
  };
  if (props.baseUrl.trim()) body.base_url = props.baseUrl.trim();
  return body;
}

async function loadStatus(refresh = false) {
  statusLoading.value = true;
  try {
    status.value = await fetchOcrStatus(refresh);
  } catch {
    status.value = null;
  } finally {
    statusLoading.value = false;
  }
}

function toPayload(err: unknown): StructuredErrorPayload {
  if (err instanceof AttachmentApiError) return err.payload;
  return parseApiErrorResponse(0, { error: { code: 'UNKNOWN', message: (err as any)?.message || 'OCR 失敗' } });
}

function resetRun() {
  estimate.value = null;
  error.value = null;
  progress.value = null;
  doneCount.value = 0;
  failedCount.value = 0;
  resultNote.value = '';
}

async function start() {
  if (!canStart.value) return;
  resetRun();
  phase.value = 'estimating';
  try {
    const est = await estimateOcr(props.attachment.id, requestBody());
    estimate.value = est;
    if (est.requires_confirmation) {
      phase.value = 'confirm';
      return;
    }
    await execute();
  } catch (err) {
    error.value = toPayload(err);
    phase.value = 'error';
  }
}

function cancelConfirm() {
  estimate.value = null;
  phase.value = 'idle';
}

async function execute() {
  const est = estimate.value;
  if (!est) return;
  phase.value = 'running';
  emit('running', true);
  progress.value = { index: 0, total: est.page_count, page: est.pages[0] ?? 0 };
  abortController = new AbortController();
  userAborted = false;
  let finished = false;
  const usedEngine = est.engine;
  try {
    await runOcr(
      props.attachment.id,
      { ...requestBody(), estimate_digest: est.requires_confirmation ? est.estimate_digest : undefined },
      {
        onProgress: (p) => {
          progress.value = { index: p.index, total: p.total, page: p.page };
          if (p.status === 'done') doneCount.value += 1;
          if (p.status === 'failed') {
            doneCount.value += 1;
            failedCount.value += 1;
          }
        },
        onDone: (d) => {
          finished = true;
          phase.value = 'idle';
          if (d.analysis) emit('done', { analysis: d.analysis, ocr: d.ocr });
        },
        onAborted: (d) => {
          finished = true;
          phase.value = 'aborted';
          resultNote.value = abortNote(usedEngine, d.saved_pages);
          if (d.saved_pages > 0) emit('partial-saved', d.saved_pages);
        },
        onError: (d) => {
          finished = true;
          error.value = d.error
            ? parseApiErrorResponse(Number(d.error.http_status) || 0, { error: d.error })
            : parseApiErrorResponse(0, { error: { code: 'OCR_FAILED' } });
          phase.value = 'error';
          const saved = d.saved_pages ?? 0;
          resultNote.value =
            saved > 0
              ? `第 ${d.page ?? '?'} 頁失敗並已停止；已完成的 ${saved} 頁已保存，之後可以再執行 OCR 補做其餘頁面。`
              : '已停止，沒有寫回任何 OCR 結果。';
          if (saved > 0) emit('partial-saved', saved);
        },
      },
      abortController.signal
    );
    if (!finished && !userAborted) {
      error.value = parseApiErrorResponse(0, { error: { code: 'OCR_FAILED', message: '連線中斷，OCR 未完成' } });
      phase.value = 'error';
    }
  } catch (err: any) {
    if (err?.name === 'AbortError' || userAborted) {
      phase.value = 'aborted';
      resultNote.value = abortNote(usedEngine, null);
      if (usedEngine === 'vision') emit('partial-saved', 0);
    } else {
      error.value = toPayload(err);
      phase.value = 'error';
    }
  } finally {
    abortController = null;
    emit('running', false);
  }
}

function abortNote(usedEngine: OcrEngine, savedPages: number | null): string {
  if (usedEngine === 'tesseract') return '已中止 OCR，沒有寫回任何結果。';
  if (savedPages === null) return '已中止視覺模型 OCR；已完成（已付費）的頁面會保留，其餘頁面之後可以再執行。';
  return savedPages > 0
    ? `已中止視覺模型 OCR；已完成的 ${savedPages} 頁已保存（已付費），其餘頁面之後可以再執行。`
    : '已中止視覺模型 OCR，沒有寫回任何結果。';
}

function abort() {
  if (!abortController) return;
  userAborted = true;
  abortController.abort();
}

function formatUsd(v: number | null | undefined): string {
  if (v === null || v === undefined) return '—';
  return `$${v.toFixed(4)}`;
}

const costText = computed(() => {
  const v = estimate.value?.vision;
  if (!v) return '';
  if (v.cost.reason === 'price_unknown') return '此模型尚未設定單價，無法估算費用（實際費用以供應商帳單為準）';
  if ((v.cost.usd_high ?? 0) === 0) return '免費金鑰：預估不計費（仍會計入每日次數與 Token 用量）';
  return `${formatUsd(v.cost.usd_low)} ～ ${formatUsd(v.cost.usd_high)}（預估）`;
});

// 金鑰、模型或引擎改變時，舊的視覺模型預估不再有效
watch(
  () => [props.apiKeyId, props.model, props.baseUrl, engine.value],
  () => {
    if (phase.value === 'confirm') {
      estimate.value = null;
      phase.value = 'idle';
    }
  }
);

watch(
  () => props.attachment.id,
  () => {
    if (phase.value !== 'running') {
      resetRun();
      phase.value = 'idle';
    }
  }
);

onMounted(() => {
  loadStatus();
});

onBeforeUnmount(() => {
  // 元件被移除（例如切換對話）時中止進行中的 OCR
  abort();
});

defineExpose({ abort, loadStatus });
</script>

<template>
  <div class="ocr-panel" data-testid="ocr-panel">
    <div class="ocr-head">
      <FileText :size="16" />
      <strong>OCR 文字辨識</strong>
      <span class="ocr-sub">共 {{ candidatePages }} 頁需要辨識</span>
    </div>

    <!-- 引擎選擇 -->
    <div class="ocr-engines" role="radiogroup" aria-label="OCR 引擎">
      <label :class="['engine-option', { active: engine === 'tesseract' }]">
        <input
          v-model="engine"
          type="radio"
          value="tesseract"
          data-testid="ocr-engine-tesseract"
          :disabled="isBusy || disabled"
        />
        <Lock :size="14" />
        <span>本機 Tesseract（免費、不連網）</span>
      </label>
      <label :class="['engine-option', { active: engine === 'vision' }]">
        <input
          v-model="engine"
          type="radio"
          value="vision"
          data-testid="ocr-engine-vision"
          :disabled="isBusy || disabled"
        />
        <Sparkles :size="14" />
        <span>視覺模型（會產生費用，送出前先確認）</span>
      </label>
    </div>

    <!-- Tesseract 狀態 -->
    <div v-if="engine === 'tesseract'" class="ocr-engine-status">
      <span v-if="statusLoading" class="muted">正在檢查 Tesseract…</span>
      <template v-else-if="tesseractReady">
        <span class="ok-text" data-testid="ocr-tesseract-ready">
          Tesseract 已就緒（{{ status?.tesseract.version || '已安裝' }}，語言：{{ status?.langs }}）
        </span>
      </template>
      <div v-else class="ocr-not-ready" data-testid="ocr-tesseract-not-ready">
        <AlertTriangle :size="14" />
        <div>
          <div>{{ status?.tesseract.hint || '無法取得 Tesseract 狀態，請確認後端已啟動。' }}</div>
          <div class="muted">安裝說明：docs/guides/ocr-setup-windows.md；也可以改選「視覺模型」。</div>
        </div>
        <button
          type="button"
          class="ocr-link-btn"
          data-testid="ocr-recheck-btn"
          :disabled="statusLoading"
          @click="loadStatus(true)"
        >
          <RefreshCw :size="12" /> 重新檢查
        </button>
      </div>
    </div>
    <div v-else class="ocr-engine-status">
      <span v-if="visionReady" class="muted" data-testid="ocr-vision-target">
        使用目前選取的模型：{{ model }}<template v-if="keyAlias">（金鑰：{{ keyAlias }}）</template>
      </span>
      <span v-else class="warn-text" data-testid="ocr-vision-missing">
        請先在上方選擇 API 金鑰與可看圖的模型。
      </span>
    </div>

    <!-- 視覺模型預估確認卡 -->
    <div
      v-if="phase === 'confirm' && estimate?.vision"
      class="ocr-confirm-card"
      data-testid="ocr-vision-estimate"
    >
      <div class="confirm-title">視覺模型 OCR 預估</div>
      <dl class="confirm-grid">
        <dt>模型</dt>
        <dd>{{ estimate.vision.model }}（{{ estimate.vision.provider }}）</dd>
        <dt>金鑰</dt>
        <dd>{{ estimate.vision.api_key_alias }}</dd>
        <dt>呼叫次數</dt>
        <dd data-testid="ocr-estimate-calls">{{ estimate.vision.calls }} 次（每頁 1 次，不自動重試）</dd>
        <dt>Token（預估）</dt>
        <dd>
          輸入 {{ estimate.vision.tokens.input_low.toLocaleString() }}～{{ estimate.vision.tokens.input_high.toLocaleString() }}，
          輸出 {{ estimate.vision.tokens.output_low.toLocaleString() }}～{{ estimate.vision.tokens.output_high.toLocaleString() }}
        </dd>
        <dt>費用</dt>
        <dd data-testid="ocr-estimate-cost">{{ costText }}</dd>
        <dt>預估時間</dt>
        <dd>約 {{ estimate.estimated_seconds }} 秒</dd>
      </dl>
      <ul class="confirm-warnings">
        <li v-for="w in estimate.warnings" :key="w" :data-testid="`ocr-warning-${w}`">
          {{ WARNING_CODE_MESSAGES[w] || w }}
        </li>
      </ul>
      <div class="confirm-actions">
        <button type="button" class="ocr-secondary-btn" data-testid="ocr-cancel-btn" @click="cancelConfirm">
          取消
        </button>
        <button
          type="button"
          class="ocr-primary-btn"
          data-testid="ocr-confirm-btn"
          :disabled="disabled"
          @click="execute"
        >
          確認送出
        </button>
      </div>
    </div>

    <!-- 執行中進度 -->
    <div v-else-if="phase === 'running'" class="ocr-running" data-testid="ocr-progress" role="status">
      <div class="running-top">
        <Loader2 :size="14" class="spin-icon" />
        <span>
          OCR 進行中：{{ doneCount }} / {{ progress?.total ?? 0 }} 頁
          <template v-if="progress?.page">（目前第 {{ progress.page }} 頁）</template>
        </span>
        <button type="button" class="ocr-abort-btn" data-testid="ocr-abort-btn" @click="abort">
          <Square :size="11" /> 中止
        </button>
      </div>
      <div class="ocr-track"><div class="ocr-fill" :style="{ width: `${progressPercent}%` }"></div></div>
      <div v-if="failedCount > 0" class="warn-text">有 {{ failedCount }} 頁辨識失敗（逾時等），完成後可以再執行補做。</div>
    </div>

    <!-- 開始按鈕 -->
    <div v-else class="ocr-start-row">
      <button
        type="button"
        class="ocr-primary-btn"
        data-testid="ocr-start-btn"
        :disabled="!canStart"
        @click="start"
      >
        <Loader2 v-if="phase === 'estimating'" :size="13" class="spin-icon" />
        {{ engine === 'tesseract' ? '開始 OCR' : '預估視覺模型 OCR 費用' }}
      </button>
      <span class="muted">OCR 結果只用於本機的摘要與問答，可能有辨識錯誤。</span>
    </div>

    <p v-if="resultNote" class="ocr-result-note" data-testid="ocr-result-note">{{ resultNote }}</p>

    <div v-if="error" class="ocr-error" data-testid="ocr-error" role="alert">
      <strong>{{ getErrorTitle(error.code) }}</strong>
      <span class="error-code-pill">{{ error.code }}</span>
      <p>{{ getFriendlyErrorMessage(error.code, error.message) }}</p>
    </div>
  </div>
</template>

<style scoped>
.ocr-panel {
  margin-top: 10px;
  padding: 10px 12px;
  border: 1px solid var(--t-border-strong);
  border-radius: var(--radius-md);
  background: var(--t-surface);
  display: flex;
  flex-direction: column;
  gap: 8px;
  color: var(--t-text);
  font-size: 0.84rem;
}

.ocr-head {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--t-primary-text);
}

.ocr-sub,
.muted {
  color: var(--t-text-muted);
  font-size: 0.78rem;
}

.ocr-engines {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.engine-option {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 10px;
  border: 1px solid var(--t-border);
  border-radius: var(--radius-sm);
  cursor: pointer;
  background: var(--t-surface-2);
}

.engine-option.active {
  border-color: var(--t-border-accent);
  background: var(--t-primary-soft);
}

.ocr-engine-status {
  font-size: 0.8rem;
}

.ok-text {
  color: var(--t-ok-fg);
}

.warn-text {
  color: var(--t-warn-fg);
  font-size: 0.8rem;
}

.ocr-not-ready {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 6px 8px;
  border: 1px solid var(--t-warn-border);
  background: var(--t-warn-bg);
  color: var(--t-warn-fg);
  border-radius: var(--radius-sm);
}

.ocr-link-btn,
.ocr-secondary-btn,
.ocr-abort-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--t-border-strong);
  background: var(--t-surface);
  color: var(--t-text);
  font-family: inherit;
  font-size: 0.78rem;
  cursor: pointer;
  white-space: nowrap;
}

.ocr-abort-btn {
  margin-left: auto;
  border-color: var(--t-err-border);
  color: var(--t-err-fg);
}

.ocr-primary-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 6px 14px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--t-border-accent);
  background: var(--t-primary-soft);
  color: var(--t-primary-text);
  font-family: inherit;
  font-size: 0.84rem;
  font-weight: 600;
  cursor: pointer;
}

.ocr-primary-btn:disabled,
.ocr-link-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.ocr-start-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.ocr-confirm-card {
  border: 1px solid var(--t-border-accent);
  border-radius: var(--radius-sm);
  padding: 8px 10px;
  background: var(--t-surface-2);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.confirm-title {
  font-weight: 600;
}

.confirm-grid {
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: 3px 12px;
  margin: 0;
}

.confirm-grid dt {
  color: var(--t-text-muted);
}

.confirm-grid dd {
  margin: 0;
}

.confirm-warnings {
  margin: 0;
  padding-left: 18px;
  color: var(--t-warn-fg);
  font-size: 0.78rem;
}

.confirm-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

.ocr-running {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.running-top {
  display: flex;
  align-items: center;
  gap: 6px;
}

.ocr-track {
  height: 6px;
  border-radius: var(--radius-full);
  background: var(--t-surface-2);
  overflow: hidden;
}

.ocr-fill {
  height: 100%;
  background: var(--t-border-accent);
  transition: width 0.2s ease;
}

.ocr-result-note {
  margin: 0;
  font-size: 0.8rem;
  color: var(--t-text-muted);
}

.ocr-error {
  border: 1px solid var(--t-err-border);
  background: var(--t-err-bg);
  color: var(--t-err-fg);
  border-radius: var(--radius-sm);
  padding: 6px 8px;
}

.ocr-error p {
  margin: 4px 0 0;
}

.error-code-pill {
  margin-left: 6px;
  font-family: var(--font-mono);
  font-size: 0.72rem;
}

.spin-icon {
  animation: ocr-spin 1s linear infinite;
}

@keyframes ocr-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
