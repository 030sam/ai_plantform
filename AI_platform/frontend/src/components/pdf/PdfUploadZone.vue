<script setup lang="ts">
import { ref, computed, watch } from 'vue';
import {
  FileText,
  Upload,
  X,
  Trash2,
  RefreshCw,
  AlertTriangle,
  Ban,
  CheckCircle2,
  Loader2,
  Info,
} from 'lucide-vue-next';
import PdfOcrPanel from './PdfOcrPanel.vue';
import {
  uploadAttachment,
  listAttachments,
  looksLikeImageFile,
  deleteAttachment,
  AttachmentApiError,
  getErrorTitle,
  getFriendlyErrorMessage,
  type AttachmentItem,
  type AttachmentAnalysis,
  type StructuredErrorPayload,
} from '../../api/attachments';

const props = withDefaults(
  defineProps<{
    conversationId: number | null;
    attachments?: AttachmentItem[];
    selectedAttachmentId?: number | null;
    disabled?: boolean;
    /** D-042：視覺模型 OCR 使用目前選取的金鑰、模型與自架網址 */
    ocrApiKeyId?: number | null;
    ocrModel?: string | null;
    ocrBaseUrl?: string;
    ocrKeyAlias?: string;
  }>(),
  {
    attachments: undefined,
    selectedAttachmentId: null,
    disabled: false,
    ocrApiKeyId: null,
    ocrModel: null,
    ocrBaseUrl: '',
    ocrKeyAlias: '',
  }
);

const emit = defineEmits<{
  (e: 'uploaded', attachment: AttachmentItem): void;
  (e: 'deleted', attachmentId: number): void;
  (e: 'select', attachment: AttachmentItem | null): void;
  (e: 'update:attachments', attachments: AttachmentItem[]): void;
  (e: 'error', error: StructuredErrorPayload): void;
  /** D-042：OCR 完成（或保存了部分頁面）後，附件的分析結果已更新 */
  (e: 'ocr-updated', attachment: AttachmentItem): void;
  (e: 'ocr-running', running: boolean): void;
}>();

const fileInputEl = ref<HTMLInputElement | null>(null);
const internalAttachments = ref<AttachmentItem[]>([]);
const isDragOver = ref(false);
const uploadState = ref<'idle' | 'uploading' | 'analyzing'>('idle');
const uploadProgress = ref(0);
const uploadingFilename = ref('');
const uploadingFileSize = ref(0);
const uploadError = ref<StructuredErrorPayload | null>(null);
const deduplicatedNotice = ref(false);
const deletingId = ref<number | null>(null);
const ocrRunning = ref(false);
const actionsDisabled = computed(() => props.disabled || ocrRunning.value);

let uploadAbortController: AbortController | null = null;

const activeAttachments = computed<AttachmentItem[]>(() =>
  props.attachments !== undefined ? props.attachments : internalAttachments.value
);

const selectedAttachment = computed<AttachmentItem | null>(() => {
  if (activeAttachments.value.length === 0) return null;
  if (props.selectedAttachmentId != null) {
    return activeAttachments.value.find((a) => a.id === props.selectedAttachmentId) ?? activeAttachments.value[0];
  }
  return activeAttachments.value[0];
});

const isMixedLowTextWarning = computed(() => {
  const att = selectedAttachment.value;
  if (!att?.analysis || att.analysis.is_scanned_suspected) return false;
  if (att.analysis.page_count <= 0) return false;
  return att.analysis.low_text_pages / att.analysis.page_count > 0.5;
});

const ocrEngineLabel = computed(() => {
  const engine = selectedAttachment.value?.analysis?.ocr_engine;
  if (engine === 'tesseract') return '本機 Tesseract';
  if (engine === 'vision') return '視覺模型';
  return 'OCR';
});

function syncAttachments(next: AttachmentItem[]) {
  if (props.attachments === undefined) {
    internalAttachments.value = next;
  }
  emit('update:attachments', next);
}

async function refreshList() {
  if (!props.conversationId) {
    syncAttachments([]);
    return;
  }
  try {
    const items = await listAttachments(props.conversationId);
    syncAttachments(items);
  } catch (err) {
    if (err instanceof AttachmentApiError) {
      emit('error', err.payload);
    }
  }
}

watch(
  () => props.conversationId,
  (newId) => {
    uploadError.value = null;
    deduplicatedNotice.value = false;
    if (props.attachments === undefined && newId) {
      refreshList();
    } else if (!newId) {
      syncAttachments([]);
    }
  },
  { immediate: true }
);

function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function approxDocumentTokens(charCount: number): number {
  return Math.max(1, Math.round(charCount));
}

function triggerFilePicker() {
  if (props.disabled || uploadState.value !== 'idle') return;
  fileInputEl.value?.click();
}

function onFileInputChange(evt: Event) {
  const input = evt.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = '';
  if (file) {
    handleUpload(file);
  }
}

// 拖放事件一律在上傳區內攔截（stopPropagation），不再冒泡到 ChatView 的 .chat-main：
// 否則同一份檔案會同時被本元件與聊天室「快速上傳」各上傳一次，聊天室遮罩也會蓋住本區。
// 停用時仍 preventDefault，避免瀏覽器直接開啟被拖入的 PDF。
function onDragEnter(evt: DragEvent) {
  evt.preventDefault();
  evt.stopPropagation();
}

function onDragOver(evt: DragEvent) {
  evt.preventDefault();
  evt.stopPropagation();
  if (props.disabled || uploadState.value !== 'idle') {
    if (evt.dataTransfer) evt.dataTransfer.dropEffect = 'none';
    return;
  }
  isDragOver.value = true;
}

function onDragLeave(evt: DragEvent) {
  evt.stopPropagation();
  isDragOver.value = false;
}

function onDrop(evt: DragEvent) {
  evt.preventDefault();
  evt.stopPropagation();
  isDragOver.value = false;
  if (props.disabled || uploadState.value !== 'idle') return;
  const file = evt.dataTransfer?.files?.[0];
  if (file) {
    handleUpload(file);
  }
}

async function handleUpload(file: File) {
  // D-046：圖片不進 PDF 工作區，請直接附在訊息裡
  if (looksLikeImageFile(file)) {
    const imgPayload: StructuredErrorPayload = {
      code: 'ATTACHMENT_TYPE_UNSUPPORTED',
      http_status: 415,
      provider: null,
      model: null,
      api_key_alias: null,
      message: 'PDF 工作區只接受 PDF。圖片請拖到對話區、貼上，或用輸入框的「附加圖片」按鈕。',
      upstream_message: null,
      retry_after_seconds: null,
      suspected_windows: null,
      local_estimate: null,
      details: null,
    };
    uploadError.value = imgPayload;
    emit('error', imgPayload);
    return;
  }
  if (!props.conversationId) {
    const errPayload: StructuredErrorPayload = {
      code: 'NOT_FOUND',
      http_status: 400,
      provider: null,
      model: null,
      api_key_alias: null,
      message: '請先建立或選擇一個對話，再上傳 PDF 附件。',
      upstream_message: null,
      retry_after_seconds: null,
      suspected_windows: null,
      local_estimate: null,
      details: null,
    };
    uploadError.value = errPayload;
    emit('error', errPayload);
    return;
  }

  uploadError.value = null;
  deduplicatedNotice.value = false;
  uploadState.value = 'uploading';
  uploadProgress.value = 0;
  uploadingFilename.value = file.name;
  uploadingFileSize.value = file.size;

  uploadAbortController = new AbortController();

  try {
    const uploaded = await uploadAttachment(props.conversationId, file, {
      signal: uploadAbortController.signal,
      onProgress: (percent) => {
        uploadProgress.value = percent;
        if (percent >= 100) {
          uploadState.value = 'analyzing';
        }
      },
    });

    deduplicatedNotice.value = Boolean(uploaded.deduplicated);

    const existingIdx = activeAttachments.value.findIndex((a) => a.id === uploaded.id);
    const nextList =
      existingIdx >= 0
        ? activeAttachments.value.map((a, idx) => (idx === existingIdx ? uploaded : a))
        : [...activeAttachments.value, uploaded];

    syncAttachments(nextList);
    emit('uploaded', uploaded);
    emit('select', uploaded);
  } catch (err: any) {
    if (err?.name === 'AbortError') {
      // 使用者主動取消上傳，不顯示錯誤卡
      return;
    }
    if (err instanceof AttachmentApiError) {
      uploadError.value = err.payload;
      emit('error', err.payload);
    } else {
      const fallback: StructuredErrorPayload = {
        code: 'UNKNOWN',
        http_status: null,
        provider: null,
        model: null,
        api_key_alias: null,
        message: err?.message || '上傳失敗，請重試。',
        upstream_message: null,
        retry_after_seconds: null,
        suspected_windows: null,
        local_estimate: null,
        details: null,
      };
      uploadError.value = fallback;
      emit('error', fallback);
    }
  } finally {
    uploadAbortController = null;
    uploadState.value = 'idle';
    uploadProgress.value = 0;
  }
}

function cancelUpload() {
  if (uploadAbortController) {
    uploadAbortController.abort();
    uploadAbortController = null;
  }
  uploadState.value = 'idle';
  uploadProgress.value = 0;
}

async function handleDelete(att: AttachmentItem) {
  if (props.disabled || deletingId.value === att.id) return;
  deletingId.value = att.id;
  try {
    await deleteAttachment(att.id);
    const nextList = activeAttachments.value.filter((a) => a.id !== att.id);
    syncAttachments(nextList);
    emit('deleted', att.id);
    if (selectedAttachment.value?.id === att.id || nextList.length === 0) {
      emit('select', nextList[0] ?? null);
    }
    deduplicatedNotice.value = false;
  } catch (err) {
    if (err instanceof AttachmentApiError) {
      uploadError.value = err.payload;
      emit('error', err.payload);
    }
  } finally {
    deletingId.value = null;
  }
}

function dismissError() {
  uploadError.value = null;
}

// ---- D-042：掃描檔 OCR ----
function onOcrRunning(running: boolean) {
  ocrRunning.value = running;
  emit('ocr-running', running);
}

function onOcrDone(attachmentId: number, payload: { analysis: AttachmentAnalysis }) {
  const target = activeAttachments.value.find((a) => a.id === attachmentId);
  if (!target) return;
  const updated: AttachmentItem = { ...target, analysis: payload.analysis };
  syncAttachments(activeAttachments.value.map((a) => (a.id === attachmentId ? updated : a)));
  emit('ocr-updated', updated);
}

// 視覺模型中止或失敗時，已完成（已付費）的頁面已寫回：重新載入附件分析
async function onOcrPartialSaved(attachmentId: number) {
  if (!props.conversationId) return;
  try {
    const items = await listAttachments(props.conversationId);
    syncAttachments(items);
    const updated = items.find((a) => a.id === attachmentId);
    if (updated) emit('ocr-updated', updated);
  } catch (err) {
    if (err instanceof AttachmentApiError) {
      emit('error', err.payload);
    }
  }
}

// D-035：PDF 功能面板開啟時，ChatView 會把丟在畫面任何位置的檔案轉交給本元件上傳
// （包含面板已有附件、上傳區未顯示的情況）。回傳 false 表示目前停用或正在上傳而未受理。
function uploadFile(file: File): boolean {
  if (props.disabled || uploadState.value !== 'idle') return false;
  handleUpload(file);
  return true;
}

defineExpose({
  refreshList,
  cancelUpload,
  uploadFile,
});
</script>

<template>
  <div class="pdf-upload-zone" data-testid="pdf-upload-zone">
    <input
      ref="fileInputEl"
      type="file"
      accept=".pdf,application/pdf"
      class="sr-only-input"
      data-testid="pdf-file-input"
      @change="onFileInputChange"
    />

    <!-- 狀態 B：上傳中 / 後端抽取文字解析中 -->
    <div
      v-if="uploadState !== 'idle'"
      class="upload-progress-card"
      data-testid="upload-progress-card"
      role="status"
    >
      <div class="progress-top">
        <div class="file-meta">
          <Loader2 :size="16" class="spin-icon" />
          <span class="filename">{{ uploadingFilename }}</span>
          <span class="filesize">({{ formatFileSize(uploadingFileSize) }})</span>
        </div>
        <button
          type="button"
          class="cancel-upload-btn"
          data-testid="cancel-upload-btn"
          @click="cancelUpload"
        >
          <X :size="14" /> 取消上傳
        </button>
      </div>

      <div class="progress-track">
        <div
          :class="['progress-fill', { indeterminate: uploadState === 'analyzing' }]"
          :style="uploadState === 'uploading' ? { width: `${uploadProgress}%` } : undefined"
        ></div>
      </div>

      <div class="progress-caption">
        <span v-if="uploadState === 'uploading'">
          上傳與文字抽取中... ({{ uploadProgress }}%)
        </span>
        <span v-else>正在抽取 PDF 文字與頁面資訊…</span>
        <span class="progress-sub">正在解析頁面文字與偵測檔案格式，過程不會阻塞對話介面。</span>
      </div>
    </div>

    <!-- 狀態 A：待機拖放／選檔區（無附件或準備新增／更換時顯示） -->
    <div
      v-else-if="activeAttachments.length === 0"
      :class="['dropzone-area', { 'drag-over': isDragOver, disabled }]"
      data-testid="pdf-dropzone"
      @dragenter="onDragEnter"
      @dragover="onDragOver"
      @dragleave="onDragLeave"
      @drop="onDrop"
    >
      <div class="dropzone-icon">
        <Upload :size="20" />
      </div>
      <div class="dropzone-text">
        <template v-if="isDragOver">
          <strong>放開滑鼠以上傳 PDF</strong>
        </template>
        <template v-else>
          <span>拖放 PDF 檔案至此處，或</span>
          <button
            type="button"
            class="pick-file-btn"
            data-testid="pick-file-btn"
            :disabled="disabled"
            @click="triggerFilePicker"
          >
            選擇 PDF 檔案
          </button>
        </template>
      </div>
      <p class="dropzone-hint">僅支援 .pdf 文件（上限 20 MB、500 頁；掃描檔上傳後可執行 OCR 文字辨識）</p>
    </div>

    <!-- 狀態 D：已上傳附件列表（AttachmentChip 管理列） -->
    <div v-else class="attachments-panel">
      <div
        v-if="deduplicatedNotice"
        class="dedup-notice"
        data-testid="deduplicated-notice"
        role="status"
      >
        <CheckCircle2 :size="15" />
        <span>此檔案已存在於目前對話，已為您載入既有解析結果</span>
      </div>

      <div class="attachment-chips-list">
        <div
          v-for="att in activeAttachments"
          :key="att.id"
          :class="[
            'attachment-chip-row',
            {
              selected: selectedAttachment?.id === att.id,
              scanned: Boolean(att.analysis?.is_scanned_suspected),
            },
          ]"
          :data-testid="`attachment-item-${att.id}`"
        >
          <button
            type="button"
            class="attachment-chip-main"
            @click="emit('select', att)"
          >
            <FileText :size="16" class="chip-icon" />
            <span class="chip-name">{{ att.original_filename }}</span>
            <span class="chip-sep">・</span>
            <span class="chip-stat">{{ att.analysis?.page_count ?? 0 }} 頁</span>
            <span class="chip-sep">・</span>
            <span v-if="att.analysis?.is_scanned_suspected" class="chip-stat">
              {{ (att.analysis?.char_count ?? 0).toLocaleString() }} 字
            </span>
            <span v-else class="chip-stat">
              ~{{ approxDocumentTokens(att.analysis?.char_count ?? 0).toLocaleString() }} tokens
            </span>
            <span class="chip-sep">・</span>
            <span class="chip-stat">{{ formatFileSize(att.file_size_bytes) }}</span>
            <span
              v-if="(att.analysis?.ocr_done_pages ?? 0) > 0"
              class="chip-ocr-badge"
              :data-testid="`ocr-badge-${att.id}`"
            >
              含 OCR 文字
            </span>
          </button>

          <div class="chip-actions">
            <button
              type="button"
              class="chip-action-btn"
              title="更換 PDF 檔案"
              :disabled="actionsDisabled"
              @click="triggerFilePicker"
            >
              <RefreshCw :size="13" /> 更換
            </button>
            <button
              type="button"
              class="chip-action-btn danger"
              :data-testid="`delete-attachment-${att.id}`"
              title="移除附件"
              :disabled="actionsDisabled || deletingId === att.id"
              @click="handleDelete(att)"
            >
              <Trash2 :size="13" />
              {{ att.analysis?.is_scanned_suspected ? '移除附件' : '移除' }}
            </button>
          </div>
        </div>
      </div>

      <!-- 混合型文件非阻斷警示 -->
      <div
        v-if="selectedAttachment?.analysis && isMixedLowTextWarning"
        class="mixed-warning-banner"
        data-testid="mixed-low-text-warning"
        role="status"
      >
        <AlertTriangle :size="16" class="warn-icon" />
        <div class="banner-copy">
          <div>
            提醒：此文件有 {{ selectedAttachment.analysis.low_text_pages }} /
            {{ selectedAttachment.analysis.page_count }} 頁文字極少，可能包含大量投影片或圖表。
          </div>
          <div class="banner-sub">
            本系統僅讀取可選取文字，圖表與圖片內容不會被納入分析。
          </div>
        </div>
      </div>

      <!-- D-042：含 OCR 文字的提醒（OCR 結果可能有辨識錯誤） -->
      <div
        v-if="selectedAttachment?.analysis && !selectedAttachment.analysis.is_scanned_suspected && (selectedAttachment.analysis.ocr_done_pages ?? 0) > 0"
        class="ocr-text-notice"
        data-testid="ocr-text-notice"
        role="status"
      >
        <Info :size="15" />
        <span>
          此文件含 {{ selectedAttachment.analysis.ocr_done_pages }} 頁 OCR 文字（{{ ocrEngineLabel }}），可能有辨識錯誤；重要的數字與專有名詞請對照原檔。
        </span>
      </div>

      <!-- 掃描疑似檔嚴格封鎖提示 -->
      <div
        v-if="selectedAttachment?.analysis?.is_scanned_suspected"
        class="scanned-block-banner"
        data-testid="scanned-warning-box"
        role="alert"
      >
        <div class="scanned-header">
          <Ban :size="17" />
          <strong>
            {{
              (selectedAttachment.analysis.ocr_candidate_pages ?? 0) > 0
                ? '偵測為掃描疑似檔案 — 請先執行 OCR 文字辨識'
                : '偵測為掃描疑似檔案 — 無法執行 AI 分析'
            }}
          </strong>
        </div>
        <p class="scanned-reason">
          原因：{{
            selectedAttachment.analysis.scan_note ||
            '每頁平均可抽取文字低於門檻，可能是掃描檔；可先執行 OCR 文字辨識。'
          }}
        </p>
        <p v-if="(selectedAttachment.analysis.ocr_candidate_pages ?? 0) > 0" class="scanned-suggestion">
          建議：用下方的 OCR 把掃描頁轉成文字（預設使用本機 Tesseract，免費），完成後即可使用摘要與問答。
        </p>
        <p v-else-if="(selectedAttachment.analysis.ocr_done_pages ?? 0) > 0" class="scanned-suggestion">
          建議：OCR 後文字仍然過少，可能是解析度太低或頁面本身沒有文字；請改用較清晰的掃描檔重新上傳。
        </p>
        <p v-else class="scanned-suggestion">
          建議：這份文件沒有可辨識的影像頁面，請確認檔案內容，或改用可選取文字的 PDF 重新上傳。
        </p>
        <p class="scanned-note">
          （說明：為避免消耗無效額度並產出空洞結果，OCR 完成前系統已停用所有分析功能且不會呼叫模型。）
        </p>

        <PdfOcrPanel
          v-if="(selectedAttachment.analysis.ocr_candidate_pages ?? 0) > 0"
          :key="selectedAttachment.id"
          :attachment="selectedAttachment"
          :api-key-id="ocrApiKeyId"
          :model="ocrModel"
          :base-url="ocrBaseUrl"
          :key-alias="ocrKeyAlias"
          :disabled="disabled"
          @running="onOcrRunning"
          @done="(p) => onOcrDone(selectedAttachment!.id, p)"
          @partial-saved="() => onOcrPartialSaved(selectedAttachment!.id)"
        />
      </div>
    </div>

    <!-- 狀態 C：上傳／解析驗證錯誤提示卡 -->
    <div
      v-if="uploadError"
      class="upload-error-card"
      data-testid="upload-error-card"
      role="alert"
    >
      <div class="error-card-header">
        <div class="error-title-group">
          <AlertTriangle :size="16" />
          <strong>{{ getErrorTitle(uploadError.code) }}</strong>
          <span class="error-code-pill">
            {{ uploadError.code }}
            <template v-if="uploadError.http_status"> · HTTP {{ uploadError.http_status }}</template>
          </span>
        </div>
        <button
          type="button"
          class="error-close-btn"
          title="關閉錯誤訊息"
          @click="dismissError"
        >
          <X :size="14" />
        </button>
      </div>
      <p class="error-friendly-msg">
        {{ getFriendlyErrorMessage(uploadError.code, uploadError.message) }}
      </p>
    </div>
  </div>
</template>

<style scoped>
.chip-ocr-badge {
  margin-left: 6px;
  padding: 1px 7px;
  border-radius: var(--radius-full);
  background: var(--t-warn-bg);
  border: 1px solid var(--t-warn-border);
  color: var(--t-warn-fg);
  font-size: 0.72rem;
  white-space: nowrap;
}

.ocr-text-notice {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 7px 10px;
  border-radius: var(--radius-sm);
  background: var(--t-warn-bg);
  border: 1px solid var(--t-warn-border);
  color: var(--t-warn-fg);
  font-size: 0.8rem;
}

.pdf-upload-zone {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.sr-only-input {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  border: 0;
}

.dropzone-area {
  border: 1.5px dashed var(--t-border-strong);
  background: var(--t-surface-2);
  border-radius: var(--radius-md);
  padding: 16px 18px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  text-align: center;
  transition: border-color 0.2s ease, background-color 0.2s ease;
}

.dropzone-area.drag-over {
  border: 2px dashed var(--t-border-accent);
  background: var(--t-primary-soft);
}

.dropzone-area.disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.dropzone-icon {
  color: var(--t-primary-text);
  display: flex;
  align-items: center;
  justify-content: center;
}

.dropzone-text {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  font-size: 0.88rem;
  color: var(--t-text);
}

.pick-file-btn {
  padding: 5px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--t-border-accent);
  background: var(--t-primary-soft);
  color: var(--t-primary-text);
  font-family: inherit;
  font-size: 0.84rem;
  font-weight: 600;
  cursor: pointer;
  transition: background-color 0.15s ease;
}

.pick-file-btn:hover:not(:disabled) {
  background: var(--t-surface-hover);
}

.pick-file-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.dropzone-hint {
  font-size: 0.76rem;
  color: var(--t-text-subtle);
}

.upload-progress-card {
  background: var(--t-surface);
  border: 1px solid var(--t-border-strong);
  border-radius: var(--radius-md);
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  box-shadow: var(--t-shadow-card);
}

.progress-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.file-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  font-size: 0.86rem;
  color: var(--t-text);
}

.filename {
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.filesize {
  color: var(--t-text-muted);
  font-size: 0.78rem;
  flex-shrink: 0;
}

.spin-icon {
  color: var(--t-stream);
  animation: spin 1s linear infinite;
  flex-shrink: 0;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.cancel-upload-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--t-err-border);
  background: var(--t-err-bg);
  color: var(--t-err-fg);
  font-family: inherit;
  font-size: 0.78rem;
  font-weight: 600;
  cursor: pointer;
  flex-shrink: 0;
}

.progress-track {
  height: 7px;
  border-radius: var(--radius-full);
  background: var(--t-seg-bg);
  overflow: hidden;
}

.progress-fill {
  height: 100%;
  border-radius: var(--radius-full);
  background: var(--t-stream);
  transition: width 0.15s ease;
}

.progress-fill.indeterminate {
  width: 45%;
  animation: pulseSlide 1.2s ease-in-out infinite;
}

@keyframes pulseSlide {
  0% {
    transform: translateX(-80%);
  }
  100% {
    transform: translateX(240%);
  }
}

.progress-caption {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 0.8rem;
  color: var(--t-stream);
}

.progress-sub {
  font-size: 0.75rem;
  color: var(--t-text-muted);
}

.attachments-panel {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.dedup-notice {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 12px;
  border-radius: var(--radius-sm);
  background: var(--t-ok-bg);
  border: 1px solid var(--t-ok-border);
  color: var(--t-ok-fg);
  font-size: 0.8rem;
}

.attachment-chips-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.attachment-chip-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 12px;
  border-radius: var(--radius-md);
  background: var(--t-chip-bg);
  border: 1px solid var(--t-border);
  color: var(--t-chip-fg);
}

.attachment-chip-row.selected {
  border-color: var(--t-border-accent);
  background: var(--t-surface);
}

.attachment-chip-row.scanned {
  border-color: var(--t-err-border);
}

.attachment-chip-main {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  min-width: 0;
  flex: 1;
  border: none;
  background: transparent;
  color: var(--t-text);
  font-family: inherit;
  font-size: 0.84rem;
  text-align: left;
  cursor: pointer;
}

.chip-icon {
  color: var(--t-primary-text);
  margin-right: 4px;
  flex-shrink: 0;
}

.chip-name {
  font-weight: 600;
}

.chip-sep {
  color: var(--t-text-subtle);
}

.chip-stat {
  color: var(--t-text-muted);
  font-family: var(--font-mono);
  font-size: 0.78rem;
}

.chip-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.chip-action-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 9px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--t-border-strong);
  background: var(--t-surface);
  color: var(--t-text-muted);
  font-family: inherit;
  font-size: 0.76rem;
  font-weight: 500;
  cursor: pointer;
}

.chip-action-btn:hover:not(:disabled) {
  color: var(--t-text);
  border-color: var(--t-border-accent);
}

.chip-action-btn.danger {
  border-color: var(--t-err-border);
  background: var(--t-err-bg);
  color: var(--t-err-fg);
}

.chip-action-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.mixed-warning-banner {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  background: var(--t-warn-bg);
  border: 1px solid var(--t-warn-border);
  color: var(--t-warn-fg);
  font-size: 0.82rem;
}

.warn-icon {
  flex-shrink: 0;
  margin-top: 2px;
}

.banner-copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.banner-sub {
  font-size: 0.78rem;
  opacity: 0.92;
}

.scanned-block-banner {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 12px 14px;
  border-radius: var(--radius-md);
  background: var(--t-err-bg);
  border: 1px solid var(--t-err-border);
  color: var(--t-err-fg);
  font-size: 0.83rem;
}

.scanned-header {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.88rem;
}

.scanned-reason,
.scanned-suggestion,
.scanned-note {
  line-height: 1.5;
}

.scanned-note {
  font-size: 0.78rem;
  opacity: 0.9;
}

.upload-error-card {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 11px 14px;
  border-radius: var(--radius-md);
  background: var(--t-err-bg);
  border: 1px solid var(--t-err-border);
  color: var(--t-err-fg);
  font-size: 0.83rem;
}

.error-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.error-title-group {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.error-code-pill {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  padding: 1px 7px;
  border-radius: var(--radius-full);
  border: 1px solid var(--t-err-border);
  background: var(--t-surface);
  color: var(--t-err-fg);
}

.error-close-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 3px;
  border: none;
  background: transparent;
  color: inherit;
  cursor: pointer;
  border-radius: var(--radius-sm);
}

.error-close-btn:hover {
  background: var(--t-hover-fill);
}

.error-friendly-msg {
  line-height: 1.5;
}
</style>
