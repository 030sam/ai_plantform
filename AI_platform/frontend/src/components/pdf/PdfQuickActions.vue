<script setup lang="ts">
import { ref, computed, reactive, watch, onMounted } from 'vue';
import {
  FileText,
  CheckSquare,
  ListTodo,
  Languages,
  Tags,
  HelpCircle,
  Pencil,
  Lock,
  AlertTriangle,
  Loader2,
  Check,
} from 'lucide-vue-next';
import {
  fetchPdfActions,
  AttachmentApiError,
  LANGUAGE_WHITELIST_DEFAULT,
  ACTION_TEXT_MAX_LENGTH,
  type AttachmentItem,
  type PdfActionItem,
  type PdfActionParamDef,
  type StructuredErrorPayload,
} from '../../api/attachments';

const props = withDefaults(
  defineProps<{
    attachment: AttachmentItem | null;
    actions?: PdfActionItem[];
    selectedActionId?: string | null;
    estimatesByAction?: Record<string, { calls?: number; disabledReason?: string }>;
    documentTokens?: number | null;
    longDocForQa?: boolean;
    disabled?: boolean;
    errorMessage?: string | null;
  }>(),
  {
    actions: undefined,
    selectedActionId: null,
    estimatesByAction: undefined,
    documentTokens: null,
    longDocForQa: false,
    disabled: false,
    errorMessage: null,
  }
);

const emit = defineEmits<{
  (e: 'select-action', payload: { action: PdfActionItem; params: Record<string, string> }): void;
  (e: 'params-change', payload: { actionId: string; params: Record<string, string> }): void;
  (e: 'actions-loaded', actions: PdfActionItem[]): void;
  (e: 'error', error: StructuredErrorPayload): void;
}>();

const internalActions = ref<PdfActionItem[]>([]);
const loading = ref(false);
const loadError = ref<string | null>(null);
const paramValues = reactive<Record<string, Record<string, string>>>({});
const validationErrors = reactive<Record<string, string>>({});

const effectiveActions = computed<PdfActionItem[]>(() =>
  props.actions !== undefined ? props.actions : internalActions.value
);

const isScannedSuspected = computed(() => Boolean(props.attachment?.analysis?.is_scanned_suspected));

const effectiveDocumentTokens = computed<number>(() => {
  if (props.documentTokens != null) return props.documentTokens;
  return props.attachment?.analysis?.char_count ?? 0;
});

function initActionParams(actions: PdfActionItem[]) {
  for (const act of actions) {
    if (!paramValues[act.id]) {
      paramValues[act.id] = {};
    }
    for (const p of act.params || []) {
      if (paramValues[act.id][p.name] === undefined) {
        if (p.type === 'enum') {
          const opts = p.options && p.options.length > 0 ? p.options : [...LANGUAGE_WHITELIST_DEFAULT];
          paramValues[act.id][p.name] = p.default || opts[0] || '';
        } else {
          paramValues[act.id][p.name] = p.default || '';
        }
      }
    }
  }
}

watch(
  effectiveActions,
  (list) => {
    initActionParams(list);
  },
  { immediate: true, deep: true }
);

async function loadActions() {
  if (props.actions !== undefined) return;
  loading.value = true;
  loadError.value = null;
  try {
    const list = await fetchPdfActions();
    internalActions.value = list;
    initActionParams(list);
    emit('actions-loaded', list);
  } catch (err) {
    if (err instanceof AttachmentApiError) {
      loadError.value = err.friendlyMessage;
      emit('error', err.payload);
    } else {
      loadError.value = '無法載入 PDF 快速功能目錄';
    }
  } finally {
    loading.value = false;
  }
}

onMounted(() => {
  if (props.actions === undefined) {
    loadActions();
  }
});

function getActionIcon(actionId: string) {
  switch (actionId) {
    case 'summary':
      return FileText;
    case 'key_points':
      return CheckSquare;
    case 'action_items':
      return ListTodo;
    case 'translate':
      return Languages;
    case 'classify':
      return Tags;
    case 'qa':
      return HelpCircle;
    case 'custom':
    default:
      return Pencil;
  }
}

function getPatternLabel(pattern: string): string {
  if (pattern === 'map_reduce') return 'Map-Reduce';
  if (pattern === 'map_only') return 'Map-only（無重疊・無 Reduce）';
  return 'Direct（單次呼叫）';
}

function isQaLongDoc(action: PdfActionItem): boolean {
  if (action.id !== 'qa') return false;
  if (props.longDocForQa) return true;
  return (
    action.doc_token_limit != null &&
    Boolean(props.attachment) &&
    effectiveDocumentTokens.value > action.doc_token_limit
  );
}

/** P3-02：長文件問答改走本機檢索（只送出與問題相關的段落），不再停用 */
function isQaRetrievalMode(action: PdfActionItem): boolean {
  return Boolean(action.retrieval_fallback) && isQaLongDoc(action);
}

/** D-073：長文件問答需要本機 Embedding 模型，但這台電腦還沒準備好（後端沒回狀態時當作就緒，維持原本行為） */
function isRetrievalNotReady(action: PdfActionItem): boolean {
  return isQaRetrievalMode(action) && action.retrieval_status?.ready === false;
}

function retrievalNotReadyText(action: PdfActionItem): string {
  const hint = action.retrieval_status?.hint || '請執行 setup.bat，選 12「下載 Embedding 模型」。';
  return `這份文件較長，問答要先用本機的 Embedding 模型找出相關段落，但這台電腦還沒準備好。${hint}`;
}

function isQaLongDocDisabled(action: PdfActionItem): boolean {
  if (action.id !== 'qa') return false;
  if (props.estimatesByAction?.qa?.disabledReason) return true;
  return isQaLongDoc(action) && !action.retrieval_fallback;
}

function getActionDisabledReason(action: PdfActionItem): string | null {
  if (isScannedSuspected.value) {
    return '掃描檔無法執行';
  }
  if (isQaLongDocDisabled(action)) {
    return props.estimatesByAction?.qa?.disabledReason || '文件過長，目前只支援短文件問答';
  }
  return props.estimatesByAction?.[action.id]?.disabledReason || null;
}

function isActionDisabled(action: PdfActionItem): boolean {
  return (
    props.disabled ||
    !props.attachment ||
    isScannedSuspected.value ||
    isQaLongDocDisabled(action) ||
    Boolean(props.estimatesByAction?.[action.id]?.disabledReason)
  );
}

function getEnumOptions(param: PdfActionParamDef): string[] {
  return param.options && param.options.length > 0
    ? param.options
    : [...LANGUAGE_WHITELIST_DEFAULT];
}

function getTextParamMaxLength(param: PdfActionParamDef): number {
  return param.max_length ?? ACTION_TEXT_MAX_LENGTH;
}

function hasTextParam(action: PdfActionItem): boolean {
  return (action.params || []).some((p) => p.type !== 'enum');
}

function getCurrentParams(action: PdfActionItem): Record<string, string> {
  const raw = paramValues[action.id] || {};
  const result: Record<string, string> = {};
  for (const p of action.params || []) {
    const val = raw[p.name] ?? '';
    result[p.name] = p.type === 'enum' ? val : val.trim();
  }
  return result;
}

function validateActionParams(action: PdfActionItem): boolean {
  validationErrors[action.id] = '';
  const raw = paramValues[action.id] || {};
  for (const p of action.params || []) {
    const val = raw[p.name] ?? '';
    if (p.type === 'enum') {
      const allowed = getEnumOptions(p);
      if (p.required && (!val || !allowed.includes(val))) {
        validationErrors[action.id] = '請從允許的語言選項中選擇目標語言。';
        return false;
      }
    } else {
      const trimmed = val.trim();
      const maxLen = getTextParamMaxLength(p);
      if (p.required && !trimmed) {
        validationErrors[action.id] =
          action.id === 'qa' ? '請輸入針對文件的問題。' : '請輸入自訂處理指令。';
        return false;
      }
      if (val.length > maxLen) {
        validationErrors[action.id] =
          action.id === 'qa'
            ? `問題不可超過 ${maxLen} 字`
            : `指令不可超過 ${maxLen} 字`;
        return false;
      }
    }
  }
  return true;
}

function onCardClick(action: PdfActionItem) {
  if (isActionDisabled(action)) return;
  if (hasTextParam(action)) {
    // 文字參數型（qa / custom）需要輸入後按「計算預估」送出；若已有合法輸入也可觸發
    const current = getCurrentParams(action);
    const allFilled = (action.params || []).every(
      (p) => !p.required || (current[p.name] && current[p.name].length > 0)
    );
    if (!allFilled) return;
  }
  if (!validateActionParams(action)) return;
  emit('select-action', { action, params: getCurrentParams(action) });
}

function onParamInput(action: PdfActionItem, param: PdfActionParamDef, value: string) {
  if (!paramValues[action.id]) paramValues[action.id] = {};
  paramValues[action.id][param.name] = value;

  if (param.type !== 'enum') {
    const maxLen = getTextParamMaxLength(param);
    if (value.length > maxLen) {
      validationErrors[action.id] =
        action.id === 'qa' ? `問題不可超過 ${maxLen} 字` : `指令不可超過 ${maxLen} 字`;
    } else if (validationErrors[action.id]) {
      validationErrors[action.id] = '';
    }
  }

  const params = getCurrentParams(action);
  emit('params-change', { actionId: action.id, params });

  if (param.type === 'enum' && props.selectedActionId === action.id && !isActionDisabled(action)) {
    if (validateActionParams(action)) {
      emit('select-action', { action, params });
    }
  }
}

function onSubmitParamAction(action: PdfActionItem) {
  if (isActionDisabled(action)) return;
  if (!validateActionParams(action)) return;
  emit('select-action', { action, params: getCurrentParams(action) });
}

defineExpose({
  loadActions,
});
</script>

<template>
  <section class="pdf-quick-actions" data-testid="pdf-quick-actions">
    <div class="section-header">
      <span v-if="isScannedSuspected" class="section-title disabled-title">
        <Lock :size="14" />
        快速功能（已停用 — 掃描疑似檔案無法執行）
      </span>
      <span v-else class="section-title">
        快速功能（點選任一項目以計算預估並確認執行）
      </span>
    </div>

    <div v-if="loading" class="actions-loading" data-testid="actions-loading">
      <Loader2 :size="15" class="spin-icon" />
      <span>正在載入快速功能目錄…</span>
    </div>

    <div v-else-if="loadError" class="actions-load-error" role="alert">
      <AlertTriangle :size="15" />
      <span>{{ loadError }}</span>
    </div>

    <div v-else class="actions-grid">
      <div
        v-for="action in effectiveActions"
        :key="action.id"
        :class="[
          'action-card',
          {
            selected: selectedActionId === action.id && !isActionDisabled(action),
            disabled: isActionDisabled(action),
            'full-row': action.id === 'custom',
          },
        ]"
        :data-testid="`action-card-${action.id}`"
      >
        <button
          type="button"
          class="action-card-trigger"
          :data-testid="`action-btn-${action.id}`"
          :disabled="isActionDisabled(action)"
          @click="onCardClick(action)"
        >
          <div class="card-top">
            <span class="card-name">
              <Lock v-if="isActionDisabled(action)" :size="14" class="lock-icon" />
              <component v-else :is="getActionIcon(action.id)" :size="15" class="action-icon" />
              <strong>{{ action.label }}</strong>
            </span>
            <span
              v-if="selectedActionId === action.id && !isActionDisabled(action)"
              class="selected-badge"
            >
              <Check :size="12" /> 選中
            </span>
            <span v-else-if="isQaLongDocDisabled(action)" class="disabled-badge">停用</span>
            <span
              v-else-if="isQaRetrievalMode(action) && !isActionDisabled(action)"
              class="retrieval-badge"
              :data-testid="`action-retrieval-badge-${action.id}`"
            >段落檢索</span>
          </div>

          <p v-if="action.description" class="card-desc">{{ action.description }}</p>

          <div class="card-meta">
            <span class="pattern-tag">{{ getPatternLabel(action.pattern) }}</span>
            <span v-if="estimatesByAction?.[action.id]?.calls != null" class="calls-tag">
              約 {{ estimatesByAction[action.id].calls }} 次呼叫
            </span>
            <span v-else-if="action.cost_note" class="cost-note">{{ action.cost_note }}</span>
          </div>
        </button>

        <!-- 停用原因說明（掃描檔或 qa 長文件） -->
        <div
          v-if="getActionDisabledReason(action)"
          class="disabled-reason"
          :data-testid="`action-disabled-reason-${action.id}`"
        >
          {{ getActionDisabledReason(action) }}
        </div>

        <!-- D-073：長文件問答需要的本機 Embedding 模型還沒準備好 → 輸入問題前就說明怎麼安裝 -->
        <div
          v-if="isRetrievalNotReady(action) && !isActionDisabled(action)"
          class="retrieval-warning"
          role="alert"
          :data-testid="`action-retrieval-not-ready-${action.id}`"
        >
          <AlertTriangle :size="13" class="retrieval-warning-icon" />
          <span>{{ retrievalNotReadyText(action) }}</span>
        </div>

        <!-- P3-02：長文件問答只送出相關段落 -->
        <div
          v-else-if="isQaRetrievalMode(action) && !isActionDisabled(action)"
          class="retrieval-note"
          :data-testid="`action-retrieval-note-${action.id}`"
        >
          文件較長：會先在本機找出與問題最相關的段落，只把這些段落送給模型（找段落不呼叫模型、不扣額度）。
          問題太籠統時可能找不到答案，可改用「摘要」。
        </div>

        <!-- 翻譯特別警示：輸出量大 -->
        <div v-if="action.id === 'translate'" class="translate-warning">
          <AlertTriangle :size="13" />
          <span>全文翻譯輸出量大（重疊為 0）</span>
        </div>

        <!-- 動態參數小表單（嚴格依 GET /api/pdf-actions 宣告渲染） -->
        <div v-if="action.params && action.params.length > 0" class="param-form">
          <template v-for="param in action.params" :key="param.name">
            <!-- 白名單下拉選單（例如 translate.target_language） -->
            <div v-if="param.type === 'enum'" class="param-field">
              <label :for="`param-${action.id}-${param.name}`" class="param-label">
                {{ param.label || '目標語言' }}：
              </label>
              <select
                :id="`param-${action.id}-${param.name}`"
                :data-testid="`param-select-${action.id}-${param.name}`"
                class="param-select"
                :value="paramValues[action.id]?.[param.name] ?? ''"
                :disabled="isActionDisabled(action)"
                @change="onParamInput(action, param, ($event.target as HTMLSelectElement).value)"
              >
                <option v-for="opt in getEnumOptions(param)" :key="opt" :value="opt">
                  {{ opt }}
                </option>
              </select>
            </div>

            <!-- 文字輸入框（例如 qa.question / custom.instruction，含字數上限與即時統計） -->
            <div v-else class="param-field">
              <div class="param-label-row">
                <label :for="`param-${action.id}-${param.name}`" class="param-label">
                  {{ param.label || (action.id === 'qa' ? '問題' : '指令') }}
                </label>
                <span class="char-counter" :data-testid="`char-count-${action.id}`">
                  {{ (paramValues[action.id]?.[param.name] ?? '').length }} /
                  {{ getTextParamMaxLength(param) }} 字
                </span>
              </div>

              <div class="text-input-row">
                <input
                  :id="`param-${action.id}-${param.name}`"
                  :data-testid="`param-input-${action.id}-${param.name}`"
                  type="text"
                  class="param-input"
                  :value="paramValues[action.id]?.[param.name] ?? ''"
                  :maxlength="getTextParamMaxLength(param)"
                  :disabled="isActionDisabled(action)"
                  :placeholder="
                    param.placeholder ||
                    (action.id === 'qa'
                      ? '輸入針對文件的問題…'
                      : '請輸入對這份 PDF 的處理指令…')
                  "
                  @input="onParamInput(action, param, ($event.target as HTMLInputElement).value)"
                  @keydown.enter.prevent="onSubmitParamAction(action)"
                />
                <button
                  type="button"
                  class="calc-estimate-btn"
                  :data-testid="`submit-param-${action.id}`"
                  :disabled="
                    isActionDisabled(action) ||
                    !(paramValues[action.id]?.[param.name] ?? '').trim()
                  "
                  @click="onSubmitParamAction(action)"
                >
                  計算預估
                </button>
              </div>
            </div>
          </template>

          <p
            v-if="validationErrors[action.id]"
            class="param-validation-error"
            :data-testid="`param-error-${action.id}`"
            role="alert"
          >
            {{ validationErrors[action.id] }}
          </p>
        </div>
      </div>
    </div>

    <div
      v-if="errorMessage"
      class="actions-inline-error"
      data-testid="actions-inline-error"
      role="alert"
    >
      <AlertTriangle :size="15" />
      <span>{{ errorMessage }}</span>
    </div>
  </section>
</template>

<style scoped>
.pdf-quick-actions {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.section-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 0.82rem;
  font-weight: 600;
  color: var(--t-text-muted);
}

.section-title.disabled-title {
  color: var(--t-err-fg);
}

.actions-loading,
.actions-load-error,
.actions-inline-error {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 12px;
  border-radius: var(--radius-sm);
  font-size: 0.82rem;
}

.actions-loading {
  background: var(--t-surface-2);
  color: var(--t-text-muted);
}

.actions-load-error,
.actions-inline-error {
  background: var(--t-err-bg);
  border: 1px solid var(--t-err-border);
  color: var(--t-err-fg);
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

.actions-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

@media (max-width: 900px) {
  .actions-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 600px) {
  .actions-grid {
    grid-template-columns: 1fr;
  }
}

.action-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 11px 12px;
  border-radius: var(--radius-md);
  background: var(--t-card-bg);
  border: 1px solid var(--t-border);
  transition: background-color 0.15s ease, border-color 0.15s ease;
}

.action-card.full-row {
  grid-column: 1 / -1;
}

.action-card:not(.disabled):hover {
  background: var(--t-card-hover);
  border-color: var(--t-border-accent);
}

.action-card.selected {
  background: var(--t-card-selected-bg);
  border-color: var(--t-border-accent);
}

.action-card.disabled {
  background: var(--t-surface-2);
  opacity: 0.55;
  cursor: not-allowed;
}

.action-card-trigger {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 5px;
  width: 100%;
  border: none;
  background: transparent;
  padding: 0;
  color: var(--t-text);
  font-family: inherit;
  text-align: left;
  cursor: pointer;
}

.action-card-trigger:disabled {
  cursor: not-allowed;
  color: var(--t-text-subtle);
}

.card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  width: 100%;
}

.card-name {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 0.88rem;
}

.action-icon {
  color: var(--t-primary);
}

.lock-icon {
  color: var(--t-text-subtle);
}

.selected-badge {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 0.72rem;
  padding: 1px 7px;
  border-radius: var(--radius-full);
  background: var(--t-primary-soft);
  color: var(--t-primary-text);
  font-weight: 600;
}

.retrieval-badge {
  font-size: 0.7rem;
  padding: 1px 7px;
  border-radius: var(--radius-full);
  background: var(--t-primary-soft);
  color: var(--t-primary-text);
}

.retrieval-note {
  margin-top: 6px;
  font-size: 0.75rem;
  line-height: 1.5;
  color: var(--t-text-muted);
}

.retrieval-warning {
  margin-top: 6px;
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-size: 0.75rem;
  line-height: 1.5;
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  background: var(--t-warn-bg);
  color: var(--t-warn-fg);
  border: 1px solid var(--t-warn-border);
}

.retrieval-warning-icon {
  flex-shrink: 0;
  margin-top: 2px;
}

.disabled-badge {
  font-size: 0.7rem;
  padding: 1px 7px;
  border-radius: var(--radius-full);
  background: var(--t-badge-light-bg);
  color: var(--t-badge-light-fg);
}

.card-desc {
  font-size: 0.78rem;
  color: var(--t-text-muted);
  line-height: 1.45;
}

.card-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 0.72rem;
  color: var(--t-text-subtle);
}

.pattern-tag {
  font-family: var(--font-mono);
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--t-chip-bg);
  color: var(--t-chip-fg);
}

.calls-tag {
  color: var(--t-primary-text);
  font-weight: 600;
}

.disabled-reason {
  font-size: 0.76rem;
  color: var(--t-err-fg);
  line-height: 1.4;
}

.translate-warning {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 0.75rem;
  padding: 4px 8px;
  border-radius: var(--radius-sm);
  background: var(--t-warn-bg);
  color: var(--t-warn-fg);
  border: 1px solid var(--t-warn-border);
}

.param-form {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-top: 4px;
  border-top: 1px solid var(--t-border);
}

.param-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.param-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.param-label {
  font-size: 0.76rem;
  color: var(--t-text-muted);
  font-weight: 600;
}

.char-counter {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  color: var(--t-text-subtle);
}

.param-select,
.param-input {
  width: 100%;
  padding: 6px 9px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--t-border-strong);
  background: var(--t-input-bg);
  color: var(--t-text);
  font-family: inherit;
  font-size: 0.81rem;
  outline: none;
}

.param-select:focus,
.param-input:focus {
  border-color: var(--t-border-accent);
  box-shadow: 0 0 0 3px var(--t-ring);
}

.param-select:disabled,
.param-input:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.text-input-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.calc-estimate-btn {
  padding: 6px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--t-border-accent);
  background: var(--t-primary-soft);
  color: var(--t-primary-text);
  font-family: inherit;
  font-size: 0.78rem;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}

.calc-estimate-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.param-validation-error {
  font-size: 0.76rem;
  color: var(--t-err-fg);
}
</style>
