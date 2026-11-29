<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted, nextTick } from 'vue';
import {
  KeyRound,
  ArrowUp,
  Square,
  Sparkles,
  CircleAlert,
  X,
  Code,
  Languages,
  FileText,
  Lightbulb,
  Sun,
  Moon,
  Paperclip,
  ChevronUp,
  Upload,
  Loader2,
  Ban,
} from 'lucide-vue-next';
import MessageHistory, { ChatMessage } from '../components/MessageHistory.vue';
import StreamingMessage, { type PdfStreamingProgress } from '../components/StreamingMessage.vue';
import ModelSelectorWidget from '../components/ModelSelectorWidget.vue';
import ConversationSidebar, { SidebarConversationItem } from '../components/ConversationSidebar.vue';
import PdfUploadZone from '../components/pdf/PdfUploadZone.vue';
import PdfQuickActions from '../components/pdf/PdfQuickActions.vue';
import PdfEstimateCard from '../components/pdf/PdfEstimateCard.vue';
import {
  fetchSSE,
  fetchPdfRunSSE,
  type SSEMetaData,
  type SSEUsageData,
} from '../api/sse';
import {
  uploadAttachment,
  estimateAttachment,
  parseApiErrorResponse,
  AttachmentApiError,
  type AttachmentItem,
  type PdfActionItem,
  type EstimateResponse,
  type StructuredErrorPayload,
} from '../api/attachments';
import { useTheme } from '../composables/useTheme';

const emit = defineEmits<{
  (e: 'navigate-tab', tab: 'chat' | 'dashboard' | 'keys' | 'modes'): void;
}>();

type ConversationItem = SidebarConversationItem;

interface APIKeyItem {
  id: number;
  alias: string;
  provider: string;
  billing_mode: string;
  base_url?: string | null;
}

interface ConvStreamSession {
  convId: number;
  isStreaming: boolean;
  isPdfRunning: boolean;
  modelName: string;
  abortController: AbortController;
  pendingUserMsg: ChatMessage | null;
  displayedText: string;
  pendingBuffer: string;
  flushTimer: ReturnType<typeof setTimeout> | null;
  pdfProgress: PdfStreamingProgress | null;
  lastProgressSnapshot: Record<string, any> | null;
  receivedMeta: SSEMetaData | null;
  receivedUsage: SSEUsageData | null;
  streamErrorPayload: StructuredErrorPayload | null;
}

const STREAM_THROTTLE_MS = 50;

const conversations = ref<ConversationItem[]>([]);
const activeConvId = ref<number | null>(null);
const activeConvTitle = ref('新對話');
const messagesByConv = ref<Record<number, ChatMessage[]>>({});
const streamSessions = ref<Record<number, ConvStreamSession>>({});
const convErrorBanners = ref<Record<number, string>>({});
const convWarningBanners = ref<Record<number, string>>({});
const globalErrorBanner = ref('');
const fetchSeqByConv: Record<number, number> = {};

const messages = computed(() =>
  activeConvId.value !== null ? (messagesByConv.value[activeConvId.value] ?? []) : []
);
const activeStream = computed<ConvStreamSession | null>(() =>
  activeConvId.value !== null ? (streamSessions.value[activeConvId.value] ?? null) : null
);
const isStreaming = computed(() => Boolean(activeStream.value?.isStreaming));
const isPdfRunning = computed(() => Boolean(activeStream.value?.isPdfRunning));
const displayedText = computed(() => activeStream.value?.displayedText ?? '');
const pdfStreamingProgress = computed(() => activeStream.value?.pdfProgress ?? null);
const errorBanner = computed(() =>
  activeConvId.value !== null
    ? (convErrorBanners.value[activeConvId.value] || globalErrorBanner.value)
    : globalErrorBanner.value
);
const warningBanner = computed(() =>
  activeConvId.value !== null ? (convWarningBanners.value[activeConvId.value] || '') : ''
);
const streamingConvIds = computed(() =>
  Object.values(streamSessions.value)
    .filter(s => s.isStreaming)
    .map(s => s.convId)
);

function setConvError(convId: number | null, msg: string) {
  if (convId === null) {
    globalErrorBanner.value = msg;
    return;
  }
  if (!msg) {
    const { [convId]: _, ...rest } = convErrorBanners.value;
    convErrorBanners.value = rest;
  } else {
    convErrorBanners.value = { ...convErrorBanners.value, [convId]: msg };
  }
}

function setConvWarning(convId: number | null, msg: string) {
  if (convId === null) return;
  if (!msg) {
    const { [convId]: _, ...rest } = convWarningBanners.value;
    convWarningBanners.value = rest;
  } else {
    convWarningBanners.value = { ...convWarningBanners.value, [convId]: msg };
  }
}

function clearActiveError() {
  globalErrorBanner.value = '';
  if (activeConvId.value !== null) {
    setConvError(activeConvId.value, '');
  }
}

function clearActiveWarning() {
  if (activeConvId.value !== null) {
    setConvWarning(activeConvId.value, '');
  }
}

function appendConvMessage(convId: number, msg: ChatMessage) {
  const prev = messagesByConv.value[convId] ?? [];
  messagesByConv.value = {
    ...messagesByConv.value,
    [convId]: [...prev, msg],
  };
}

function startStreamSession(
  convId: number,
  options: {
    modelName: string;
    isPdfRunning: boolean;
    pendingUserMsg: ChatMessage;
    pdfProgress?: PdfStreamingProgress | null;
    lastProgressSnapshot?: Record<string, any> | null;
  }
): ConvStreamSession {
  const prev = streamSessions.value[convId];
  if (prev?.flushTimer) {
    clearTimeout(prev.flushTimer);
  }
  const session: ConvStreamSession = {
    convId,
    isStreaming: true,
    isPdfRunning: options.isPdfRunning,
    modelName: options.modelName,
    abortController: new AbortController(),
    pendingUserMsg: options.pendingUserMsg,
    displayedText: '',
    pendingBuffer: '',
    flushTimer: null,
    pdfProgress: options.pdfProgress ?? null,
    lastProgressSnapshot: options.lastProgressSnapshot ?? null,
    receivedMeta: null,
    receivedUsage: null,
    streamErrorPayload: null,
  };
  streamSessions.value = { ...streamSessions.value, [convId]: session };
  return streamSessions.value[convId];
}

function appendChunkToSession(convId: number, chunk: string) {
  const sess = streamSessions.value[convId];
  if (!sess || !sess.isStreaming) return;
  sess.pendingBuffer += chunk;
  if (!sess.flushTimer) {
    sess.flushTimer = setTimeout(() => {
      const cur = streamSessions.value[convId];
      if (!cur) return;
      if (cur.pendingBuffer) {
        cur.displayedText += cur.pendingBuffer;
        cur.pendingBuffer = '';
      }
      cur.flushTimer = null;
    }, STREAM_THROTTLE_MS);
  }
}

function flushStreamSession(convId: number): string {
  const sess = streamSessions.value[convId];
  if (!sess) return '';
  if (sess.flushTimer) {
    clearTimeout(sess.flushTimer);
    sess.flushTimer = null;
  }
  if (sess.pendingBuffer) {
    sess.displayedText += sess.pendingBuffer;
    sess.pendingBuffer = '';
  }
  return sess.displayedText;
}

function finishStreamSession(convId: number): string {
  const finalText = flushStreamSession(convId);
  const sess = streamSessions.value[convId];
  if (sess) {
    sess.isStreaming = false;
    sess.isPdfRunning = false;
    sess.pdfProgress = null;
  }
  return finalText;
}

function removeStreamSession(convId: number) {
  const sess = streamSessions.value[convId];
  if (sess) {
    if (sess.flushTimer) {
      clearTimeout(sess.flushTimer);
    }
    try {
      sess.abortController.abort();
    } catch {
      // ignore
    }
    const { [convId]: _, ...rest } = streamSessions.value;
    streamSessions.value = rest;
  }
}

const keys = ref<APIKeyItem[]>([]);
const selectedKeyId = ref<number | null>(null);
// P-23：預設模型與 PO 決定（D-002）一致：Gemini 主力為 gemini-3.5-flash-lite
const selectedModel = ref('gemini-3.5-flash-lite');
const customBaseUrl = ref('');

watch(selectedKeyId, (newVal) => {
  try {
    if (newVal !== null) {
      localStorage.setItem('ai_platform_selected_key_id', String(newVal));
    }
  } catch (e) {
    // ignore
  }
});

watch(customBaseUrl, (newUrl) => {
  try {
    if (newUrl) {
      localStorage.setItem('ai_platform_custom_base_url', newUrl);
    } else {
      localStorage.removeItem('ai_platform_custom_base_url');
    }
  } catch (e) {
    // ignore
  }
});

// ---- 介面狀態 (雙主題 + 新版首頁互動) ----
const { theme, setTheme } = useTheme();
const textareaEl = ref<HTMLTextAreaElement | null>(null);

const suggestions = [
  { icon: Code, hue: 'blue', title: '協助除錯', desc: '貼上錯誤訊息，一起找出原因', prompt: '我遇到一個錯誤，請幫我分析可能的原因與修正方式：\n\n' },
  { icon: Languages, hue: 'violet', title: '翻譯與潤飾', desc: '中英互譯，讓語氣更自然', prompt: '請幫我把下面這段文字翻譯並潤飾成自然流暢的英文：\n\n' },
  { icon: FileText, hue: 'green', title: '整理摘要', desc: '把長文濃縮成重點', prompt: '請幫我把以下內容整理成條列式重點摘要：\n\n' },
  { icon: Lightbulb, hue: 'amber', title: '激發靈感', desc: '腦力激盪與方案比較', prompt: '我想做一個新專案，請給我 5 個不同方向的點子並比較優缺點。' },
];

function autoResize() {
  const el = textareaEl.value;
  if (!el) return;
  el.style.height = 'auto';
  el.style.height = Math.min(el.scrollHeight, 200) + 'px';
}

function applySuggestion(prompt: string) {
  inputText.value = prompt;
  nextTick(() => {
    autoResize();
    textareaEl.value?.focus();
  });
}

function onModelQuickSelect(newModelId: string, newBaseUrl?: string) {
  selectedModel.value = newModelId;
  if (newBaseUrl !== undefined) {
    customBaseUrl.value = newBaseUrl.trim();
  }
  try {
    localStorage.setItem('ai_platform_selected_model', newModelId);
  } catch (e) {
    // ignore
  }
  // 若非自架端點，自動適配相符供應商的金鑰
  if (!customBaseUrl.value) {
    const lower = newModelId.toLowerCase();
    const provider =
      lower.includes('gemini') || lower.includes('gemma') || lower === 'antigravity'
        ? 'gemini'
        : 'anthropic';
    const matchingKey = keys.value.find(k => k.provider.toLowerCase() === provider);
    if (matchingKey) {
      selectedKeyId.value = matchingKey.id;
    }
  } else {
    const customKey = keys.value.find(k => ['custom', 'openai'].includes(k.provider.toLowerCase()));
    if (customKey) {
      selectedKeyId.value = customKey.id;
    }
  }
}

const inputText = ref('');

// D-034：一般聊天超過長上下文門檻時，需使用者按「同意並送出」才會以階梯價執行
interface PendingTierConfirm {
  text: string;
  model: string;
  keyId: number | null;
  detail: Record<string, any> | null;
  message: string;
}
const pendingTierConfirms = ref<Record<number, PendingTierConfirm>>({});
const activeTierConfirm = computed<PendingTierConfirm | null>(() =>
  activeConvId.value !== null ? (pendingTierConfirms.value[activeConvId.value] ?? null) : null
);
let confirmTieredForNextSend = false;

function clearTierConfirm(convId: number | null) {
  if (convId === null) return;
  if (!(convId in pendingTierConfirms.value)) return;
  const next = { ...pendingTierConfirms.value };
  delete next[convId];
  pendingTierConfirms.value = next;
}

function formatTierUsd(val: unknown): string {
  const n = Number(val);
  return Number.isFinite(n) ? `$${n.toFixed(4)}` : '未提供';
}

async function agreeTierConfirm() {
  const convId = activeConvId.value;
  const pending = activeTierConfirm.value;
  if (convId === null || !pending || isStreaming.value) return;
  clearTierConfirm(convId);
  inputText.value = pending.text;
  // 若使用者在確認前換了模型或金鑰，同意不沿用；後端會依新設定重新判斷是否需要確認
  confirmTieredForNextSend = pending.model === selectedModel.value && pending.keyId === selectedKeyId.value;
  await sendMessage();
}

function cancelTierConfirm() {
  const convId = activeConvId.value;
  const pending = activeTierConfirm.value;
  if (convId === null || !pending) return;
  clearTierConfirm(convId);
  if (!inputText.value.trim()) {
    inputText.value = pending.text;
  }
}
const messagesContainer = ref<HTMLElement | null>(null);

// ---- 第二階段 PDF 分析與快速功能狀態 ----
const showPdfPanel = ref(false);
const pdfAttachments = ref<AttachmentItem[]>([]);
const selectedAttachment = ref<AttachmentItem | null>(null);
const selectedAction = ref<PdfActionItem | null>(null);
const selectedActionParams = ref<Record<string, string>>({});
const lastEstimatedParams = ref<Record<string, string>>({});
const currentEstimate = ref<EstimateResponse | null>(null);
const isEstimating = ref(false);
const estimateStale = ref(false);
const estimateError = ref<StructuredErrorPayload | null>(null);
const quickActionsError = ref<string | null>(null);
const estimatesByAction = ref<Record<string, { calls?: number; disabledReason?: string }>>({});
const lastEstimateDocTokens = ref<number | null>(null);
const isLongDocForQa = ref(false);

// ---- 輸入框直覺式 PDF 上傳與夾帶生成狀態 ----
const composerAttachment = ref<AttachmentItem | null>(null);
const composerUploadState = ref<'idle' | 'uploading' | 'analyzing'>('idle');
const composerUploadProgress = ref(0);
const composerUploadingFilename = ref('');
const isChatDragOver = ref(false);
let composerUploadAbort: AbortController | null = null;
let dragEnterCounter = 0;
const pdfUploadZoneRef = ref<InstanceType<typeof PdfUploadZone> | null>(null);

const selectedKeyObj = computed(() => keys.value.find(k => k.id === selectedKeyId.value) ?? null);
const effectiveKeyObj = computed(() => {
  const { effectiveApiKeyId } = getRequestKeyContext();
  return effectiveApiKeyId !== null ? (keys.value.find(k => k.id === effectiveApiKeyId) ?? null) : null;
});

function resetPdfFlowState(clearAttachments = false) {
  if (clearAttachments) {
    pdfAttachments.value = [];
    selectedAttachment.value = null;
    composerAttachment.value = null;
  }
  cancelComposerUpload();
  selectedAction.value = null;
  selectedActionParams.value = {};
  lastEstimatedParams.value = {};
  currentEstimate.value = null;
  isEstimating.value = false;
  estimateStale.value = false;
  estimateError.value = null;
  quickActionsError.value = null;
  estimatesByAction.value = {};
  lastEstimateDocTokens.value = null;
  isLongDocForQa.value = false;
}

function hasDragFiles(evt: DragEvent): boolean {
  const dt = evt.dataTransfer;
  if (!dt) return false;
  if (Array.from(dt.types ?? []).includes('Files')) return true;
  return (dt.files?.length ?? 0) > 0;
}

function onChatDragEnter(evt: DragEvent) {
  if (!hasDragFiles(evt)) return;
  evt.preventDefault();
  dragEnterCounter++;
  isChatDragOver.value = true;
}

function onChatDragOver(evt: DragEvent) {
  if (!hasDragFiles(evt)) return;
  evt.preventDefault();
  isChatDragOver.value = true;
}

function onChatDragLeave(evt: DragEvent) {
  if (!hasDragFiles(evt)) return;
  dragEnterCounter = Math.max(0, dragEnterCounter - 1);
  if (dragEnterCounter === 0) {
    isChatDragOver.value = false;
  }
}

function onChatDrop(evt: DragEvent) {
  evt.preventDefault();
  dragEnterCounter = 0;
  isChatDragOver.value = false;
  const file = evt.dataTransfer?.files?.[0];
  if (!file) return;
  // D-035：PDF 功能面板開啟時，拖放一律交給面板上傳（加入面板清單並設為目前檔案），不走聊天快速上傳
  if (showPdfPanel.value) {
    if (isStreaming.value || isPdfRunning.value) return;
    pdfUploadZoneRef.value?.uploadFile(file);
    return;
  }
  if (isStreaming.value || composerUploadState.value !== 'idle' || isEstimating.value) return;
  handleQuickPdfUpload(file);
}

function cancelComposerUpload() {
  if (composerUploadAbort) {
    composerUploadAbort.abort();
    composerUploadAbort = null;
  }
  composerUploadState.value = 'idle';
  composerUploadProgress.value = 0;
  composerUploadingFilename.value = '';
}

function detachComposerAttachment() {
  composerAttachment.value = null;
}

async function handleQuickPdfUpload(file: File) {
  if (composerUploadState.value !== 'idle') return;
  if (!activeConvId.value) {
    await createNewConversation();
    if (!activeConvId.value) return;
  }
  const targetConvId = activeConvId.value;

  setConvError(targetConvId, '');
  globalErrorBanner.value = '';
  composerUploadState.value = 'uploading';
  composerUploadProgress.value = 0;
  composerUploadingFilename.value = file.name;
  composerUploadAbort = new AbortController();

  try {
    const uploaded = await uploadAttachment(targetConvId, file, {
      signal: composerUploadAbort.signal,
      onProgress: (pct) => {
        composerUploadProgress.value = pct;
        if (pct >= 100) {
          composerUploadState.value = 'analyzing';
        }
      },
    });
    if (activeConvId.value !== targetConvId) return;

    composerAttachment.value = uploaded;
    selectedAttachment.value = uploaded;
    const existsIdx = pdfAttachments.value.findIndex(a => a.id === uploaded.id);
    pdfAttachments.value =
      existsIdx >= 0
        ? pdfAttachments.value.map((a, idx) => (idx === existsIdx ? uploaded : a))
        : [...pdfAttachments.value, uploaded];
    resetPdfFlowState(false);
    composerAttachment.value = uploaded;
    nextTick(() => {
      textareaEl.value?.focus();
    });
  } catch (err: any) {
    if (err?.name === 'AbortError') return;
    const msg =
      err instanceof AttachmentApiError
        ? err.friendlyMessage
        : err?.message || 'PDF 上傳失敗，請確認格式後重試';
    setConvError(targetConvId, msg);
  } finally {
    composerUploadAbort = null;
    composerUploadState.value = 'idle';
    composerUploadProgress.value = 0;
    composerUploadingFilename.value = '';
  }
}

watch([selectedKeyId, selectedModel, customBaseUrl], () => {
  if (currentEstimate.value) {
    estimateStale.value = true;
  }
});

function getRequestKeyContext() {
  // P-15：配合後端 P-06 防呆（已選金鑰時不得以不同網址覆蓋其端點），決定實際送出的 api_key_id 與 base_url：
  // 1. 金鑰本身已綁定 base_url → 只送金鑰 ID，不再附上輸入框（或 localStorage 殘留）的網址，由後端使用金鑰自己的端點
  // 2. 自架類型金鑰（custom / openai）但未綁定網址 → 送金鑰 ID + 輸入框網址
  // 3. 雲端金鑰（gemini / anthropic）但輸入框有網址 → 視為「無金鑰自架 API」，不送雲端金鑰 ID，避免金鑰被送到自架端點
  // 4. 輸入框沒有網址 → 送目前選取的金鑰 ID
  const inputBaseUrl = customBaseUrl.value.trim();
  const keyObj = selectedKeyObj.value;
  const keyOwnBaseUrl = (keyObj?.base_url || '').trim();
  const isSelfHostedKey = Boolean(keyObj && ['custom', 'openai'].includes(keyObj.provider.toLowerCase()));

  let effectiveApiKeyId: number | null;
  let trimmedCustomBaseUrl: string;
  if (keyObj && keyOwnBaseUrl) {
    effectiveApiKeyId = keyObj.id;
    trimmedCustomBaseUrl = '';
  } else if (inputBaseUrl) {
    effectiveApiKeyId = keyObj && isSelfHostedKey ? keyObj.id : null;
    trimmedCustomBaseUrl = inputBaseUrl;
  } else {
    effectiveApiKeyId = selectedKeyId.value;
    trimmedCustomBaseUrl = '';
  }
  return { trimmedCustomBaseUrl, effectiveApiKeyId };
}

async function togglePdfPanel() {
  if (isStreaming.value) return;
  if (!showPdfPanel.value && !activeConvId.value) {
    await createNewConversation();
  }
  showPdfPanel.value = !showPdfPanel.value;
}

function onPdfAttachmentsUpdated(list: AttachmentItem[]) {
  pdfAttachments.value = list;
  if (list.length === 0) {
    selectedAttachment.value = null;
    resetPdfFlowState(false);
  } else if (!selectedAttachment.value || !list.some(a => a.id === selectedAttachment.value!.id)) {
    selectedAttachment.value = list[0];
  }
}

function onPdfUploaded(att: AttachmentItem) {
  selectedAttachment.value = att;
  composerAttachment.value = att;
  resetPdfFlowState(false);
}

function onPdfSelected(att: AttachmentItem | null) {
  if (selectedAttachment.value?.id !== att?.id) {
    selectedAttachment.value = att;
    composerAttachment.value = att;
    resetPdfFlowState(false);
  }
}

function onPdfDeleted(attId: number) {
  if (composerAttachment.value?.id === attId) {
    composerAttachment.value = null;
  }
  if (selectedAttachment.value?.id === attId) {
    selectedAttachment.value = null;
    resetPdfFlowState(false);
  }
}

function onPdfComponentError(err: StructuredErrorPayload) {
  if (err.code === 'ACTION_DOC_TOO_LONG' && selectedAction.value?.id === 'qa') {
    isLongDocForQa.value = true;
    estimatesByAction.value = {
      ...estimatesByAction.value,
      qa: { disabledReason: '文件過長，目前只支援短文件問答' },
    };
  }
  estimateError.value = err;
}

async function runEstimate(action: PdfActionItem, params: Record<string, string>) {
  if (!selectedAttachment.value || selectedAttachment.value.analysis.is_scanned_suspected) return;
  const { effectiveApiKeyId, trimmedCustomBaseUrl } = getRequestKeyContext();
  if (!effectiveApiKeyId && !trimmedCustomBaseUrl) {
    estimateError.value = {
      code: 'KEY_UNUSABLE',
      http_status: 409,
      provider: null,
      model: selectedModel.value,
      api_key_alias: null,
      message: '請先在上方選擇可用的 API Key，或設定自架端點位置',
      upstream_message: null,
      retry_after_seconds: null,
      suspected_windows: null,
      local_estimate: null,
      details: null,
    };
    return;
  }

  isEstimating.value = true;
  estimateError.value = null;
  quickActionsError.value = null;
  estimateStale.value = false;

  try {
    const res = await estimateAttachment(selectedAttachment.value.id, {
      api_key_id: effectiveApiKeyId,
      model: selectedModel.value,
      base_url: trimmedCustomBaseUrl || undefined,
      action_id: action.id,
      params,
    });
    currentEstimate.value = res;
    lastEstimatedParams.value = { ...params };
    lastEstimateDocTokens.value = res.tokens.document;
    estimatesByAction.value = {
      ...estimatesByAction.value,
      [action.id]: { calls: res.calls.total },
    };
  } catch (err: any) {
    currentEstimate.value = null;
    if (err instanceof AttachmentApiError) {
      if (err.code === 'ACTION_DOC_TOO_LONG' && action.id === 'qa') {
        isLongDocForQa.value = true;
        estimatesByAction.value = {
          ...estimatesByAction.value,
          qa: { disabledReason: '文件過長，目前只支援短文件問答' },
        };
        quickActionsError.value = err.friendlyMessage;
      } else if (err.code === 'ACTION_PARAM_INVALID' || err.code === 'ACTION_DOC_TOO_LONG') {
        quickActionsError.value = err.friendlyMessage;
      }
      estimateError.value = err.payload;
    } else {
      estimateError.value = {
        code: 'UNKNOWN',
        http_status: null,
        provider: null,
        model: selectedModel.value,
        api_key_alias: selectedKeyObj.value?.alias ?? null,
        message: err?.message || '預估計算失敗',
        upstream_message: null,
        retry_after_seconds: null,
        suspected_windows: null,
        local_estimate: null,
        details: null,
      };
    }
  } finally {
    isEstimating.value = false;
  }
}

async function onSelectPdfAction(payload: { action: PdfActionItem; params: Record<string, string> }) {
  selectedAction.value = payload.action;
  selectedActionParams.value = { ...payload.params };
  await runEstimate(payload.action, payload.params);
}

function onPdfActionParamsChange(payload: { actionId: string; params: Record<string, string> }) {
  if (selectedAction.value?.id !== payload.actionId) return;
  selectedActionParams.value = { ...payload.params };
  if (
    currentEstimate.value &&
    JSON.stringify(payload.params) !== JSON.stringify(lastEstimatedParams.value)
  ) {
    estimateStale.value = true;
  }
}

function onCancelEstimate() {
  currentEstimate.value = null;
  estimateError.value = null;
  estimateStale.value = false;
  selectedAction.value = null;
}

async function recalculateEstimate() {
  if (!selectedAction.value) return;
  await runEstimate(selectedAction.value, selectedActionParams.value);
}

function formatActionUserText(action: PdfActionItem | null, params: Record<string, string>): string {
  if (!action) return 'PDF 分析';
  if (action.id === 'translate' && params.target_language) {
    return `翻譯成${params.target_language}`;
  }
  if (action.id === 'qa' && params.question) {
    return `問答：${params.question}`;
  }
  if (action.id === 'custom' && params.instruction) {
    return `自訂指令：${params.instruction}`;
  }
  return action.label;
}

function normalizeSseErrorPayload(
  errData: any,
  fallbackPhase?: string | null,
  fallbackIndex?: number | null
): StructuredErrorPayload {
  const raw = errData?.error && typeof errData.error === 'object' ? errData.error : errData;
  return {
    code: raw?.code || 'UNKNOWN',
    http_status: raw?.http_status ?? null,
    provider: raw?.provider ?? null,
    model: raw?.model ?? selectedModel.value ?? null,
    api_key_alias: raw?.api_key_alias ?? selectedKeyObj.value?.alias ?? null,
    message: raw?.message ?? null,
    upstream_message: raw?.upstream_message ?? null,
    retry_after_seconds: raw?.retry_after_seconds ?? null,
    suspected_windows: Array.isArray(raw?.suspected_windows) ? raw.suspected_windows : null,
    local_estimate: raw?.local_estimate ?? null,
    details: raw?.details ?? null,
    phase: errData?.phase ?? raw?.phase ?? fallbackPhase ?? null,
    index: errData?.index ?? raw?.index ?? fallbackIndex ?? null,
  };
}

function syncReloadedAssistantPdfState(
  targetConvId: number,
  meta: SSEMetaData | null,
  status: 'completed' | 'aborted' | 'failed',
  partialText: string,
  usage: SSEUsageData | null,
  progressSnapshot: Record<string, any>,
  errorPayload: StructuredErrorPayload | null
) {
  const convMsgs = [...(messagesByConv.value[targetConvId] ?? [])];
  const targetIdx = meta?.assistant_message_id
    ? convMsgs.findIndex(m => m.id === meta.assistant_message_id)
    : (() => {
        for (let i = convMsgs.length - 1; i >= 0; i--) {
          if (convMsgs[i].role === 'assistant') return i;
        }
        return -1;
      })();

  if (targetIdx >= 0) {
    const existing = convMsgs[targetIdx];
    convMsgs[targetIdx] = {
      ...existing,
      status: status === 'aborted' || status === 'failed' ? status : existing.status,
      usage: existing.usage ?? (usage || (status === 'aborted' ? { input_tokens: 0, output_tokens: 0, is_estimated: true } : undefined)),
      metadata: {
        ...(existing.metadata || {}),
        pdf_progress: existing.metadata?.pdf_progress ?? progressSnapshot,
        ...(errorPayload && !existing.metadata?.error ? { error: errorPayload } : {}),
      },
    };
    messagesByConv.value = { ...messagesByConv.value, [targetConvId]: convMsgs };
    return;
  }

  if (status === 'aborted' || status === 'failed' || partialText) {
    convMsgs.push({
      id: meta?.assistant_message_id ?? Date.now() + 1,
      conversation_id: targetConvId,
      role: 'assistant',
      status,
      content_blocks: partialText ? [{ type: 'text', text: partialText }] : [],
      model: streamSessions.value[targetConvId]?.modelName || selectedModel.value,
      usage: usage || (status === 'aborted' ? { input_tokens: 0, output_tokens: 0, is_estimated: true } : undefined),
      metadata: {
        pdf_progress: progressSnapshot,
        ...(errorPayload ? { error: errorPayload } : {}),
      },
      created_at: new Date().toISOString(),
    });
    messagesByConv.value = { ...messagesByConv.value, [targetConvId]: convMsgs };
  }
}

async function onConfirmPdfRun(estimate: EstimateResponse) {
  const att = selectedAttachment.value;
  if (!att || att.analysis.is_scanned_suspected || isStreaming.value) return;
  if (estimateStale.value || !estimate.estimate_digest) return;

  if (!activeConvId.value) {
    await createNewConversation();
    if (!activeConvId.value) return;
  }
  const targetConvId = activeConvId.value;
  if (streamSessions.value[targetConvId]?.isStreaming) return;

  const wasComposerAttached = composerAttachment.value?.id === att.id;
  if (wasComposerAttached) {
    composerAttachment.value = null;
  }

  const { effectiveApiKeyId, trimmedCustomBaseUrl } = getRequestKeyContext();
  if (!effectiveApiKeyId && !trimmedCustomBaseUrl) {
    estimateError.value = {
      code: 'KEY_UNUSABLE',
      http_status: 409,
      provider: null,
      model: selectedModel.value,
      api_key_alias: null,
      message: '請先在上方選擇可用的 API Key，或於右下角設定自架端點位置',
      upstream_message: null,
      retry_after_seconds: null,
      suspected_windows: null,
      local_estimate: null,
      details: null,
    };
    return;
  }

  const runModel = selectedModel.value;
  setConvError(targetConvId, '');
  setConvWarning(targetConvId, '');
  estimateError.value = null;
  quickActionsError.value = null;

  const initialPhase = estimate.strategy === 'direct' ? 'direct' : 'map';
  let completedMapCount = 0;
  let lastProgressSnapshot: Record<string, any> = {
    phase: initialPhase,
    index: 1,
    total: estimate.chunk_count || 1,
    completed_chunks: 0,
    chunk_count: estimate.chunk_count || 1,
    strategy: estimate.strategy,
  };

  const tempUserId = Date.now();
  const tempUserMsg: ChatMessage = {
    id: tempUserId,
    conversation_id: targetConvId,
    role: 'user',
    status: 'completed',
    content_blocks: [
      { type: 'text', text: formatActionUserText(selectedAction.value, selectedActionParams.value) },
      {
        type: 'file',
        attachment_id: att.id,
        mime_type: att.mime_type || 'application/pdf',
        filename: att.original_filename,
        page_count: att.analysis.page_count,
      },
    ],
    created_at: new Date().toISOString(),
  };

  const session = startStreamSession(targetConvId, {
    modelName: runModel,
    isPdfRunning: true,
    pendingUserMsg: tempUserMsg,
    pdfProgress: {
      strategy: estimate.strategy,
      actionId: estimate.action_id,
      actionLabel: selectedAction.value?.label ?? estimate.action_id,
      phase: initialPhase,
      index: 1,
      total: estimate.chunk_count || 1,
      status: 'start',
      completedMapCount: 0,
      chunkCount: estimate.chunk_count || 1,
    },
    lastProgressSnapshot,
  });

  appendConvMessage(targetConvId, tempUserMsg);
  if (activeConvId.value === targetConvId) {
    showPdfPanel.value = false;
    scrollToBottom();
  }

  let receivedMeta: SSEMetaData | null = null;
  let receivedUsage: SSEUsageData | null = null;
  let streamErrorPayload: StructuredErrorPayload | null = null;
  let doneHandled = false;

  try {
    await fetchPdfRunSSE(
      targetConvId,
      {
        attachment_id: att.id,
        api_key_id: effectiveApiKeyId,
        model: runModel,
        base_url: trimmedCustomBaseUrl || undefined,
        action_id: estimate.action_id,
        params: selectedActionParams.value,
        estimate_digest: estimate.estimate_digest,
        // D-034：只有預估套用階梯價（必經預估卡按下確認）時才帶同意旗標
        ...(estimate.cost?.tiered?.applies ? { confirm_tiered_pricing: true } : {}),
      },
      {
        onMeta: (metaData) => {
          receivedMeta = metaData;
          session.receivedMeta = metaData;
          if (session.pdfProgress) {
            session.pdfProgress = {
              ...session.pdfProgress,
              strategy: metaData.strategy ?? session.pdfProgress.strategy,
              chunkCount: metaData.chunk_count ?? session.pdfProgress.chunkCount,
            };
          }
          lastProgressSnapshot.strategy = metaData.strategy ?? lastProgressSnapshot.strategy;
          lastProgressSnapshot.chunk_count = metaData.chunk_count ?? lastProgressSnapshot.chunk_count;
          session.lastProgressSnapshot = lastProgressSnapshot;
        },
        onWarning: (warnData) => {
          setConvWarning(targetConvId, warnData?.message || `[${warnData?.code || 'WARNING'}] 額度警示`);
        },
        onProgress: (prog) => {
          if (prog.phase === 'map' && prog.status === 'done') {
            completedMapCount = Math.max(completedMapCount, prog.index || 0);
          }
          session.pdfProgress = {
            ...(session.pdfProgress || {}),
            phase: prog.phase,
            index: prog.index,
            total: prog.total,
            status: prog.status,
            pages: prog.pages ?? null,
            message: prog.message ?? null,
            completedMapCount,
          };
          lastProgressSnapshot = {
            ...lastProgressSnapshot,
            phase: prog.phase,
            index: prog.index,
            total: prog.total,
            completed_chunks: completedMapCount,
          };
          session.lastProgressSnapshot = lastProgressSnapshot;
          if (activeConvId.value === targetConvId) {
            scrollToBottom();
          }
        },
        onDelta: (data) => {
          appendChunkToSession(targetConvId, data.text);
          if (activeConvId.value === targetConvId) {
            scrollToBottom();
          }
        },
        onUsage: (usageData) => {
          receivedUsage = usageData;
          session.receivedUsage = usageData;
        },
        onError: (errData) => {
          streamErrorPayload = normalizeSseErrorPayload(
            errData,
            lastProgressSnapshot.phase,
            lastProgressSnapshot.index
          );
          session.streamErrorPayload = streamErrorPayload;
          const upstream = streamErrorPayload.upstream_message
            ? `：${streamErrorPayload.upstream_message}`
            : '';
          setConvError(targetConvId, `[${streamErrorPayload.code}] ${streamErrorPayload.message || 'PDF 分析失敗'}${upstream}`);
        },
        onDone: async (doneData) => {
          doneHandled = true;
          const finalText = finishStreamSession(targetConvId);
          await loadConversations();
          await reloadConversationMessages(targetConvId);
          const finalStatus =
            doneData?.status === 'failed' || streamErrorPayload
              ? 'failed'
              : doneData?.status === 'aborted'
                ? 'aborted'
                : 'completed';
          syncReloadedAssistantPdfState(
            targetConvId,
            receivedMeta,
            finalStatus,
            finalText,
            receivedUsage,
            lastProgressSnapshot,
            streamErrorPayload
          );
        },
      },
      session.abortController.signal
    );

    if (!doneHandled) {
      const finalText = finishStreamSession(targetConvId);
      await reloadConversationMessages(targetConvId);
      syncReloadedAssistantPdfState(
        targetConvId,
        receivedMeta,
        streamErrorPayload ? 'failed' : 'completed',
        finalText,
        receivedUsage,
        lastProgressSnapshot,
        streamErrorPayload
      );
    }
  } catch (err: any) {
    const partialText = finishStreamSession(targetConvId);

    if (err?.name === 'AbortError') {
      await reloadConversationMessages(targetConvId);
      syncReloadedAssistantPdfState(
        targetConvId,
        receivedMeta,
        'aborted',
        partialText,
        receivedUsage,
        lastProgressSnapshot,
        null
      );
    } else if (!receivedMeta) {
      // SSE 尚未建立即被後端 JSON 拒絕（例如 403 QUOTA_HARD_LIMIT / PRICE_UNKNOWN / 409 ESTIMATE_STALE）
      messagesByConv.value = {
        ...messagesByConv.value,
        [targetConvId]: (messagesByConv.value[targetConvId] ?? []).filter(m => m.id !== tempUserId),
      };
      const structured = err?.errorDetail
        ? normalizeSseErrorPayload({ error: err.errorDetail })
        : parseApiErrorResponse(err?.status || 500, { detail: err?.message });
      setConvError(targetConvId, err?.message || 'PDF 分析請求被拒絕');
      if (activeConvId.value === targetConvId) {
        estimateError.value = structured;
        if (structured.code === 'ESTIMATE_STALE' || structured.code === 'ESTIMATE_NOT_CONFIRMED') {
          estimateStale.value = true;
        }
        if (structured.code === 'ACTION_DOC_TOO_LONG' && estimate.action_id === 'qa') {
          isLongDocForQa.value = true;
          estimatesByAction.value = {
            ...estimatesByAction.value,
            qa: { disabledReason: '文件過長，目前只支援短文件問答' },
          };
        }
        showPdfPanel.value = true;
      }
    } else {
      const structured = normalizeSseErrorPayload(
        { error: err?.errorDetail || { code: err?.errorCode || 'NETWORK_ERROR', message: err?.message } },
        lastProgressSnapshot.phase,
        lastProgressSnapshot.index
      );
      setConvError(targetConvId, err?.message || '連線錯誤');
      await reloadConversationMessages(targetConvId);
      syncReloadedAssistantPdfState(
        targetConvId,
        receivedMeta,
        'failed',
        partialText,
        receivedUsage,
        lastProgressSnapshot,
        structured
      );
    }
  } finally {
    if (streamSessions.value[targetConvId] === session) {
      const { [targetConvId]: _, ...rest } = streamSessions.value;
      streamSessions.value = rest;
    }
  }
}

const customEndpointKeyId = computed(() => {
  const selectedKeyObj = keys.value.find(k => k.id === selectedKeyId.value);
  if (!selectedKeyObj) return null;
  if (['custom', 'openai'].includes(selectedKeyObj.provider.toLowerCase()) || Boolean(selectedKeyObj.base_url)) {
    return selectedKeyObj.id;
  }
  return null;
});

const showEmptyState = computed(() => messages.value.length === 0 && !isStreaming.value);

watch(inputText, () => nextTick(autoResize));

function scrollToBottom() {
  nextTick(() => {
    if (messagesContainer.value) {
      messagesContainer.value.scrollTop = messagesContainer.value.scrollHeight;
    }
  });
}

async function loadConversations() {
  try {
    const res = await fetch('/api/conversations');
    if (res.ok) {
      conversations.value = await res.json();
      if (conversations.value.length > 0 && !activeConvId.value) {
        selectConversation(conversations.value[0].id);
      }
    }
  } catch (err) {
    console.error('載入對話清單失敗:', err);
  }
}

async function loadKeys() {
  try {
    const res = await fetch('/api/keys');
    if (res.ok) {
      keys.value = await res.json();
      if (keys.value.length > 0 && !selectedKeyId.value) {
        let savedKeyId: number | null = null;
        try {
          const raw = localStorage.getItem('ai_platform_selected_key_id');
          if (raw) {
            const parsed = Number(raw);
            if (keys.value.some(k => k.id === parsed)) {
              savedKeyId = parsed;
            }
          }
        } catch (e) {
          // ignore
        }
        selectedKeyId.value = savedKeyId ?? keys.value[0].id;
      }
    }
  } catch (err) {
    console.error('載入金鑰失敗:', err);
  }
}

async function reloadConversationMessages(targetId: number) {
  const mySeq = (fetchSeqByConv[targetId] = (fetchSeqByConv[targetId] || 0) + 1);
  try {
    const res = await fetch(`/api/conversations/${targetId}/messages`);
    if (!res.ok) return;
    const fetched: ChatMessage[] = await res.json();
    if (mySeq !== fetchSeqByConv[targetId]) return;

    const sess = streamSessions.value[targetId];
    let normalized = fetched;
    if (sess?.isStreaming) {
      const placeholderId = sess.receivedMeta?.assistant_message_id ?? null;
      if (placeholderId !== null) {
        normalized = normalized.filter(m => m.id !== placeholderId);
      }
      const metaUserId = sess.receivedMeta?.user_message_id ?? null;
      if (
        sess.pendingUserMsg &&
        (metaUserId === null || !normalized.some(m => m.id === metaUserId)) &&
        !normalized.some(m => m.id === sess.pendingUserMsg!.id)
      ) {
        normalized = [...normalized, sess.pendingUserMsg];
      }
    }

    messagesByConv.value = {
      ...messagesByConv.value,
      [targetId]: normalized,
    };
    if (activeConvId.value === targetId) {
      scrollToBottom();
    }
  } catch (err) {
    console.error('載入訊息失敗:', err);
  }
}

async function createNewConversation() {
  try {
    const res = await fetch('/api/conversations', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: '新對話' }),
    });
    if (res.ok) {
      const newConv: ConversationItem = await res.json();
      messagesByConv.value = { ...messagesByConv.value, [newConv.id]: [] };
      activeConvId.value = newConv.id;
      activeConvTitle.value = newConv.title || '新對話';
      globalErrorBanner.value = '';
      showPdfPanel.value = false;
      resetPdfFlowState(true);
      conversations.value = [
        newConv,
        ...conversations.value.filter(c => c.id !== newConv.id),
      ];
      await loadConversations();
      if (!conversations.value.some(c => c.id === newConv.id)) {
        conversations.value = [newConv, ...conversations.value];
      }
      await reloadConversationMessages(newConv.id);
    }
  } catch (err) {
    console.error('建立對話失敗:', err);
  }
}

async function renameConversation(id: number, newTitle: string) {
  try {
    const res = await fetch(`/api/conversations/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: newTitle }),
    });
    if (res.ok) {
      const updated: ConversationItem = await res.json();
      const idx = conversations.value.findIndex(c => c.id === id);
      if (idx !== -1) {
        conversations.value[idx] = updated;
      }
      if (activeConvId.value === id) {
        activeConvTitle.value = updated.title;
      }
      await loadConversations();
    }
  } catch (err) {
    console.error('修改對話標籤失敗:', err);
  }
}

async function togglePinConversation(id: number, isPinned: boolean) {
  try {
    const res = await fetch(`/api/conversations/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ is_pinned: isPinned }),
    });
    if (res.ok) {
      await loadConversations();
    }
  } catch (err) {
    console.error('置頂狀態更新失敗:', err);
  }
}

async function deleteConversation(id: number) {
  try {
    const res = await fetch(`/api/conversations/${id}`, {
      method: 'DELETE',
    });
    if (res.ok || res.status === 204) {
      removeStreamSession(id);
      const { [id]: _m, ...restMsgs } = messagesByConv.value;
      messagesByConv.value = restMsgs;
      setConvError(id, '');
      setConvWarning(id, '');
      conversations.value = conversations.value.filter(c => c.id !== id);
      if (activeConvId.value === id) {
        if (conversations.value.length > 0) {
          await selectConversation(conversations.value[0].id);
        } else {
          activeConvId.value = null;
          activeConvTitle.value = '新對話';
        }
      }
    }
  } catch (err) {
    console.error('刪除對話失敗:', err);
  }
}

async function selectConversation(id: number) {
  const isSwitching = activeConvId.value !== id;
  activeConvId.value = id;
  globalErrorBanner.value = '';
  const found = conversations.value.find(c => c.id === id);
  if (found) {
    activeConvTitle.value = found.title;
  } else if (isSwitching) {
    activeConvTitle.value = '對話';
  }
  if (isSwitching) {
    showPdfPanel.value = false;
    resetPdfFlowState(true);
  }
  await reloadConversationMessages(id);
}

async function sendWithComposerAttachment(att: AttachmentItem, text: string) {
  if (isEstimating.value || isStreaming.value) return;
  if (!activeConvId.value) {
    await createNewConversation();
    if (!activeConvId.value) return;
  }
  const targetConvId = activeConvId.value;

  if (att.analysis?.is_scanned_suspected) {
    selectedAttachment.value = att;
    setConvError(targetConvId, '此檔案疑似掃描型 PDF（無足夠可抽取文字），系統不支援 OCR，無法送出模型處理。');
    showPdfPanel.value = true;
    return;
  }

  if (text.length > 500) {
    setConvError(targetConvId, '針對 PDF 的指令不可超過 500 字，請精簡後再送出。');
    return;
  }

  const { effectiveApiKeyId, trimmedCustomBaseUrl } = getRequestKeyContext();
  if (!effectiveApiKeyId && !trimmedCustomBaseUrl) {
    setConvError(targetConvId, '請先在上方選擇可用的 API Key，或於右下角「自架 API」設定自架端點位置');
    return;
  }

  const actionId = text ? 'custom' : 'summary';
  const params: Record<string, string> = text ? { instruction: text } : {};
  const actionObj: PdfActionItem = {
    id: actionId,
    label: text ? '自訂指令' : '摘要',
    pattern: 'map_reduce',
    params: [],
  };

  setConvError(targetConvId, '');
  globalErrorBanner.value = '';
  selectedAttachment.value = att;
  selectedAction.value = actionObj;
  selectedActionParams.value = { ...params };
  isEstimating.value = true;
  estimateError.value = null;
  estimateStale.value = false;

  try {
    const est = await estimateAttachment(att.id, {
      api_key_id: effectiveApiKeyId,
      model: selectedModel.value,
      base_url: trimmedCustomBaseUrl || undefined,
      action_id: actionId,
      params,
    });
    currentEstimate.value = est;
    lastEstimatedParams.value = { ...params };
    lastEstimateDocTokens.value = est.tokens.document;
    estimatesByAction.value = {
      ...estimatesByAction.value,
      [actionId]: { calls: est.calls.total },
    };
    isEstimating.value = false;

    inputText.value = '';
    if (!est.requires_confirmation) {
      // 單次呼叫（direct）免二次確認，直接進入 SSE 生成回答
      await onConfirmPdfRun(est);
    } else {
      // 多分塊 Map-Reduce 依硬性規範 #23 必須經預估卡確認後方可執行
      showPdfPanel.value = true;
    }
  } catch (err: any) {
    isEstimating.value = false;
    currentEstimate.value = null;
    if (err instanceof AttachmentApiError) {
      setConvError(targetConvId, err.friendlyMessage);
      estimateError.value = err.payload;
      showPdfPanel.value = true;
    } else {
      setConvError(targetConvId, err?.message || 'PDF 預估失敗');
    }
  }
}

async function sendMessage() {
  const text = inputText.value.trim();
  if (isStreaming.value || isEstimating.value) return;
  if (composerAttachment.value) {
    await sendWithComposerAttachment(composerAttachment.value, text);
    return;
  }
  if (!text) return;

  if (!activeConvId.value) {
    await createNewConversation();
    if (!activeConvId.value) return;
  }
  const targetConvId = activeConvId.value;
  if (streamSessions.value[targetConvId]?.isStreaming) return;

  if (!selectedKeyId.value && !customBaseUrl.value.trim()) {
    setConvError(targetConvId, '請先在上方選擇可用的 API Key，或於右下角「自架 API」設定自架端點位置');
    return;
  }

  const sendModel = selectedModel.value;
  const confirmTiered = confirmTieredForNextSend;
  confirmTieredForNextSend = false;
  clearTierConfirm(targetConvId);
  setConvError(targetConvId, '');
  setConvWarning(targetConvId, '');
  globalErrorBanner.value = '';
  inputText.value = '';

  // 樂觀加入使用者訊息到發問所屬對話
  const tempUserMsg: ChatMessage = {
    id: Date.now(),
    conversation_id: targetConvId,
    role: 'user',
    status: 'completed',
    content_blocks: [{ type: 'text', text }],
    created_at: new Date().toISOString(),
  };
  const session = startStreamSession(targetConvId, {
    modelName: sendModel,
    isPdfRunning: false,
    pendingUserMsg: tempUserMsg,
  });

  appendConvMessage(targetConvId, tempUserMsg);
  if (activeConvId.value === targetConvId) {
    scrollToBottom();
  }

  try {
    const { trimmedCustomBaseUrl, effectiveApiKeyId } = getRequestKeyContext();

    await fetchSSE(
      `/api/conversations/${targetConvId}/chat`,
      {
        content_blocks: [{ type: 'text', text }],
        api_key_id: effectiveApiKeyId,
        model: sendModel,
        base_url: trimmedCustomBaseUrl || undefined,
        ...(confirmTiered ? { confirm_tiered_pricing: true } : {}),
      },
      {
        onMeta: (metaData) => {
          session.receivedMeta = metaData;
        },
        onDelta: (data) => {
          appendChunkToSession(targetConvId, data.text);
          if (activeConvId.value === targetConvId) {
            scrollToBottom();
          }
        },
        onWarning: (warnData) => {
          setConvWarning(targetConvId, warnData?.message || `[${warnData?.code || 'WARNING'}] 額度警示`);
        },
        onError: (errData) => {
          const err = errData?.error;
          const upstream = err?.upstream_message ? `：${err.upstream_message}` : '';
          setConvError(targetConvId, `[${err?.code || 'ERROR'}] ${err?.message || '發生錯誤'}${upstream}`);
        },
        onDone: async () => {
          finishStreamSession(targetConvId);
          // 重新載入清單與該對話專屬訊息（絕不誤寫入目前切換中的其他對話）
          await loadConversations();
          await reloadConversationMessages(targetConvId);
        },
      },
      session.abortController.signal
    );
  } catch (err: any) {
    if (err.name === 'AbortError') {
      console.log('使用者手動中止生成');
    } else if (err.errorCode === 'TIERED_PRICE_CONFIRM_REQUIRED') {
      // D-034：尚未建立訊息、未呼叫模型；顯示階梯價確認面板，按「同意並送出」才會重送
      pendingTierConfirms.value = {
        ...pendingTierConfirms.value,
        [targetConvId]: {
          text,
          model: sendModel,
          keyId: selectedKeyId.value,
          detail: (err.errorDetail?.details as Record<string, any>) ?? null,
          message: err.errorDetail?.message || err.message || '本次輸入超過長上下文門檻，將改用階梯價',
        },
      };
    } else {
      setConvError(targetConvId, err.message || '連線錯誤');
    }
    finishStreamSession(targetConvId);
    await reloadConversationMessages(targetConvId);
  } finally {
    if (streamSessions.value[targetConvId] === session) {
      const { [targetConvId]: _, ...rest } = streamSessions.value;
      streamSessions.value = rest;
    }
  }
}

function stopGeneration() {
  if (activeConvId.value === null) return;
  const sess = streamSessions.value[activeConvId.value];
  if (sess) {
    sess.abortController.abort();
  }
}

onUnmounted(() => {
  cancelComposerUpload();
  for (const sess of Object.values(streamSessions.value)) {
    if (sess.flushTimer) {
      clearTimeout(sess.flushTimer);
      sess.flushTimer = null;
    }
  }
});

onMounted(() => {
  try {
    const saved = localStorage.getItem('ai_platform_selected_model');
    if (saved) {
      selectedModel.value = saved;
    }
    const savedBaseUrl = localStorage.getItem('ai_platform_custom_base_url');
    if (savedBaseUrl) {
      customBaseUrl.value = savedBaseUrl;
    }
  } catch (e) {
    // ignore
  }
  loadConversations();
  loadKeys();
});
</script>

<template>
  <div class="chat-container" :data-theme="theme">
    <!-- 左側現代化對話清單側邊欄 (含漢堡選單：置頂 / 修改標籤 / 刪除，並支援雙主題) -->
    <ConversationSidebar
      :conversations="conversations"
      :active-conv-id="activeConvId"
      :streaming-conv-ids="streamingConvIds"
      @select="selectConversation"
      @create="createNewConversation"
      @rename="renameConversation"
      @toggle-pin="togglePinConversation"
      @delete="deleteConversation"
    />

    <!-- 右側對話區域 -->
    <section
      class="chat-main"
      @dragenter="onChatDragEnter"
      @dragover="onChatDragOver"
      @dragleave="onChatDragLeave"
      @drop="onChatDrop"
    >
      <!-- 全域拖放上傳 PDF 遮罩 -->
      <div v-if="isChatDragOver" class="chat-drop-overlay" data-testid="chat-drop-overlay">
        <div class="chat-drop-box">
          <Upload :size="28" />
          <template v-if="showPdfPanel">
            <strong>放開滑鼠即可上傳到 PDF 功能面板</strong>
            <span>會加入面板的檔案清單並設為目前檔案；支援 20 MB／500 頁以內文字型 PDF</span>
          </template>
          <template v-else>
            <strong>放開滑鼠即可上傳 PDF 至目前對話</strong>
            <span>支援 20 MB／500 頁以內文字型 PDF</span>
          </template>
        </div>
      </div>
      <!-- 頂部標題、模型、Key 與主題切換 -->
      <header class="chat-header">
        <div class="conv-heading">
          <h2>{{ activeConvTitle }}</h2>
          <span class="model-chip" :title="'目前模型：' + selectedModel">
            <span class="model-dot"></span>{{ selectedModel }}
          </span>
          <span v-if="customBaseUrl" class="model-chip custom-url-chip" :title="'自架 API 位置：' + customBaseUrl">
            🖥️ {{ customBaseUrl }}
          </span>
        </div>

        <div class="controls">
          <label class="key-select">
            <KeyRound :size="15" class="key-icon" />
            <span class="key-label">金鑰</span>
            <select v-model="selectedKeyId" :disabled="isStreaming">
              <option v-for="k in keys" :key="k.id" :value="k.id">
                {{ k.alias }} ({{ k.provider }})
              </option>
            </select>
          </label>

          <!-- 淺色 / 深色切換 -->
          <div class="theme-switch" role="group" aria-label="切換淺色或深色模式">
            <button
              type="button"
              :class="['theme-btn', { active: theme === 'light' }]"
              :aria-pressed="theme === 'light'"
              title="淺色模式"
              @click="setTheme('light')"
            >
              <Sun :size="15" />
            </button>
            <button
              type="button"
              :class="['theme-btn', { active: theme === 'dark' }]"
              :aria-pressed="theme === 'dark'"
              title="深色模式"
              @click="setTheme('dark')"
            >
              <Moon :size="15" />
            </button>
          </div>
        </div>
      </header>

      <!-- 錯誤橫幅 (含 HTTP 403 QUOTA_HARD_LIMIT / PRICE_UNKNOWN 提示) -->
      <div v-if="errorBanner" class="error-banner" role="alert">
        <CircleAlert :size="16" />
        <span class="error-banner-text">{{ errorBanner }}</span>
        <button
          v-if="errorBanner.includes('PRICE_UNKNOWN') || errorBanner.includes('單價')"
          type="button"
          class="banner-action-btn"
          data-testid="goto-pricing-btn"
          @click="emit('navigate-tab', 'keys')"
        >
          前往「金鑰管理」設定單價 →
        </button>
        <button class="banner-close" type="button" title="關閉" @click="clearActiveError">
          <X :size="15" />
        </button>
      </div>

      <!-- D-034：長上下文階梯價確認（未按同意前不會送出、不會計費） -->
      <div
        v-if="activeTierConfirm"
        class="tier-confirm-panel"
        role="alertdialog"
        aria-label="長上下文階梯價確認"
        data-testid="tier-confirm-panel"
      >
        <div class="tier-confirm-title">
          <CircleAlert :size="16" />
          <strong>本次會套用長上下文階梯價，需要你同意才會送出</strong>
        </div>
        <ul v-if="activeTierConfirm.detail" class="tier-confirm-list">
          <li>
            本次輸入約 {{ Number(activeTierConfirm.detail.input_tokens || 0).toLocaleString() }} Tokens，
            超過 {{ Number(activeTierConfirm.detail.threshold_tokens || 0).toLocaleString() }} Tokens 門檻
          </li>
          <li>
            輸入單價：{{ formatTierUsd(activeTierConfirm.detail.base_input_price_per_m) }} →
            <strong>{{ formatTierUsd(activeTierConfirm.detail.tier_input_price_per_m) }}</strong> ／ 1M Tokens
          </li>
          <li>
            輸出單價：{{ formatTierUsd(activeTierConfirm.detail.base_output_price_per_m) }} →
            <strong>{{ formatTierUsd(activeTierConfirm.detail.tier_output_price_per_m) }}</strong> ／ 1M Tokens
          </li>
          <li data-testid="tier-confirm-amount">
            輸入費用約 <strong>{{ formatTierUsd(activeTierConfirm.detail.tiered_usd) }}</strong>
            （基本價 {{ formatTierUsd(activeTierConfirm.detail.base_usd) }}，多
            <strong>{{ formatTierUsd(activeTierConfirm.detail.extra_usd) }}</strong>）；輸出費用依實際長度另計
          </li>
          <li>本機估算，實際以帳單為準</li>
        </ul>
        <p v-else class="tier-confirm-text">{{ activeTierConfirm.message }}</p>
        <div class="tier-confirm-actions">
          <button type="button" class="btn-tier-cancel" data-testid="tier-cancel-btn" @click="cancelTierConfirm">
            取消
          </button>
          <button
            type="button"
            class="btn-tier-agree"
            data-testid="tier-agree-btn"
            :disabled="isStreaming"
            @click="agreeTierConfirm"
          >
            同意並送出
          </button>
        </div>
      </div>

      <!-- 軟上限 / 限流警告橫幅 (SSE warning 事件) -->
      <div v-if="warningBanner" class="warning-banner" role="status">
        <CircleAlert :size="16" />
        <span>{{ warningBanner }}</span>
        <button class="banner-close" type="button" title="關閉" @click="clearActiveWarning">
          <X :size="15" />
        </button>
      </div>

      <!-- 訊息列表滾動區 -->
      <div class="messages-container" ref="messagesContainer">
        <div class="thread">
          <!-- 空狀態：歡迎畫面 + 快速開始 -->
          <div v-if="showEmptyState" class="empty-state">
            <span class="eyebrow"><span class="eyebrow-dot"></span>AI PLATFORM · BYOK</span>

            <div class="hero-orb">
              <Sparkles :size="30" :stroke-width="2" />
            </div>
            <h3>今天想聊些什麼？</h3>
            <p>選擇一個起點，或直接在下方輸入你的問題</p>

            <div class="suggestion-grid">
              <button
                v-for="s in suggestions"
                :key="s.title"
                type="button"
                :class="['suggestion-card', 'hue-' + s.hue]"
                @click="applySuggestion(s.prompt)"
              >
                <span class="s-icon"><component :is="s.icon" :size="19" /></span>
                <span class="s-text">
                  <span class="s-title">{{ s.title }}</span>
                  <span class="s-desc">{{ s.desc }}</span>
                </span>
              </button>
            </div>
          </div>

          <MessageHistory :messages="messages" />
          <StreamingMessage
            v-if="isStreaming"
            :text="displayedText"
            :model-name="activeStream?.modelName || selectedModel"
            :pdf-progress="isPdfRunning ? pdfStreamingProgress : null"
          />
        </div>
      </div>

      <!-- PDF 文件分析工作面板（情境式展開抽屜） -->
      <section v-if="showPdfPanel" class="pdf-workspace" data-testid="pdf-workspace">
        <header class="pdf-workspace-header">
          <div class="pdf-workspace-title">
            <Paperclip :size="15" />
            <span>PDF 文件分析工作區</span>
          </div>
          <button
            type="button"
            class="pdf-collapse-btn"
            title="收合 PDF 工作區"
            @click="showPdfPanel = false"
          >
            <ChevronUp :size="15" /> 收合
          </button>
        </header>

        <PdfUploadZone
          ref="pdfUploadZoneRef"
          :conversation-id="activeConvId"
          :selected-attachment-id="selectedAttachment?.id ?? null"
          :disabled="isStreaming || isPdfRunning"
          @update:attachments="onPdfAttachmentsUpdated"
          @uploaded="onPdfUploaded"
          @select="onPdfSelected"
          @deleted="onPdfDeleted"
          @error="onPdfComponentError"
        />

        <PdfQuickActions
          v-if="selectedAttachment"
          :attachment="selectedAttachment"
          :selected-action-id="selectedAction?.id ?? null"
          :estimates-by-action="estimatesByAction"
          :document-tokens="lastEstimateDocTokens"
          :long-doc-for-qa="isLongDocForQa"
          :disabled="isStreaming || isEstimating"
          :error-message="quickActionsError"
          @select-action="onSelectPdfAction"
          @params-change="onPdfActionParamsChange"
          @error="onPdfComponentError"
        />

        <PdfEstimateCard
          v-if="selectedAttachment && (isEstimating || currentEstimate || estimateError || selectedAttachment.analysis.is_scanned_suspected)"
          :attachment="selectedAttachment"
          :estimate="currentEstimate"
          :loading="isEstimating"
          :action-label="selectedAction?.label || ''"
          :action-params="selectedActionParams"
          :billing-mode="effectiveKeyObj?.billing_mode || 'free'"
          :key-alias="effectiveKeyObj?.alias || (customBaseUrl.trim() ? '自架 API' : '')"
          :model-name="selectedModel"
          :stale="estimateStale"
          :error="estimateError"
          :submitting="isPdfRunning"
          @confirm="onConfirmPdfRun"
          @cancel="onCancelEstimate"
          @recalculate="recalculateEstimate"
        />
      </section>

      <!-- 底部輸入列 -->
      <footer class="chat-input-area">
        <div class="input-wrapper">
          <!-- 上傳中即時進度列 -->
          <div
            v-if="composerUploadState !== 'idle'"
            class="composer-upload-bar"
            data-testid="composer-upload-progress"
            role="status"
          >
            <Loader2 :size="14" class="spin-icon" />
            <span class="composer-upload-name">{{ composerUploadingFilename }}</span>
            <span class="composer-upload-pct">
              {{ composerUploadState === 'uploading' ? `上傳中 ${composerUploadProgress}%` : '解析抽取文字中…' }}
            </span>
            <button
              type="button"
              class="composer-cancel-upload-btn"
              @click="cancelComposerUpload"
            >
              取消
            </button>
          </div>

          <!-- 已夾帶 PDF 附件膠囊（可直接打字＋按 Enter 生成） -->
          <div
            v-else-if="composerAttachment"
            :class="['composer-pdf-bar', { scanned: composerAttachment.analysis?.is_scanned_suspected }]"
            data-testid="composer-pdf-pill"
          >
            <div class="composer-pdf-meta">
              <Ban v-if="composerAttachment.analysis?.is_scanned_suspected" :size="15" class="scanned-icon" />
              <FileText v-else :size="15" class="pdf-icon" />
              <span class="composer-pdf-name">{{ composerAttachment.original_filename }}</span>
              <span class="composer-pdf-stats">
                {{ composerAttachment.analysis?.page_count ?? 0 }} 頁
                <template v-if="composerAttachment.analysis?.is_scanned_suspected">
                  · ⚠️ 疑似掃描檔（無文字，不支援 OCR）
                </template>
                <template v-else>
                  · 已就緒，輸入問題或留空直接送出即可生成
                </template>
              </span>
            </div>
            <div class="composer-pdf-actions">
              <button
                type="button"
                class="composer-more-btn"
                data-testid="composer-open-workspace-btn"
                @click="showPdfPanel = true"
              >
                7 項功能 / 預估
              </button>
              <button
                type="button"
                class="composer-detach-btn"
                data-testid="composer-detach-pdf-btn"
                title="從本次提問移除夾帶（仍保留於 PDF 工作區）"
                @click="detachComposerAttachment"
              >
                <X :size="14" />
              </button>
            </div>
          </div>

          <textarea
            ref="textareaEl"
            v-model="inputText"
            :placeholder="composerAttachment ? '輸入針對這份 PDF 的指令（留空直接按發送＝自動產生摘要）…' : '輸入訊息，或拖曳 PDF 到此處上傳…'"
            rows="1"
            @keydown.enter.exact.prevent="sendMessage"
          ></textarea>

          <div class="input-bar">
            <div class="input-bar-left">
              <button
                type="button"
                :class="['pdf-toggle-btn', { active: showPdfPanel }]"
                data-testid="toggle-pdf-panel-btn"
                :disabled="isStreaming"
                title="展開 PDF 快速功能選單、檔案管理與預估卡"
                @click="togglePdfPanel"
              >
                <Paperclip :size="15" />
                <span>PDF 功能</span>
              </button>
              <span class="input-hint"><kbd>Enter</kbd> 發送　<kbd>Shift</kbd> + <kbd>Enter</kbd> 換行</span>
            </div>

            <button
              v-if="isStreaming"
              type="button"
              class="stop-btn"
              @click="stopGeneration"
            >
              <Square :size="13" fill="currentColor" />
              停止生成
            </button>
            <button
              v-else
              type="button"
              class="send-btn"
              :disabled="isEstimating || (!inputText.trim() && !(composerAttachment && !composerAttachment.analysis?.is_scanned_suspected))"
              :title="isEstimating ? '正在預估費用…' : '發送'"
              @click="sendMessage"
            >
              <Loader2 v-if="isEstimating" :size="17" class="spin-icon" />
              <ArrowUp v-else :size="18" :stroke-width="2.6" />
            </button>
          </div>
        </div>
      </footer>
    </section>

    <!-- 右下角現代化 AI 模型快速選擇器 (每 ROW 2 個，上限 6 個，含自架 API 位置設定) -->
    <ModelSelectorWidget
      v-model="selectedModel"
      v-model:base-url="customBaseUrl"
      :api-key-id="customEndpointKeyId"
      @change="onModelQuickSelect"
    />
  </div>
</template>

<style scoped>
.chat-container {
  display: flex;
  height: calc(100vh - 64px);
  background-color: var(--t-bg);
  color: var(--t-text);
  position: relative;
  transition: background-color 0.25s ease;
}

/* ───────── 主對話區 ───────── */
.chat-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  background: var(--t-bg);
  position: relative;
  transition: background-color 0.25s ease;
}

/* 科技感背景：頂部彩色光暈 + 點陣格線，往下淡出 */
.chat-main::before {
  content: '';
  position: absolute;
  inset: 0;
  pointer-events: none;
  background:
    radial-gradient(720px 340px at 18% -90px, var(--t-glow-a), transparent 70%),
    radial-gradient(620px 320px at 88% -70px, var(--t-glow-b), transparent 70%),
    radial-gradient(var(--t-dot) 1px, transparent 1.2px);
  background-size: auto, auto, 24px 24px;
  -webkit-mask-image: linear-gradient(to bottom, #000 0%, #000 30%, transparent 80%);
  mask-image: linear-gradient(to bottom, #000 0%, #000 30%, transparent 80%);
}

.chat-header,
.error-banner,
.messages-container,
.chat-input-area {
  position: relative;
  z-index: 1;
}

.chat-header {
  height: 60px;
  flex-shrink: 0;
  padding: 0 28px;
  background: var(--t-glass);
  backdrop-filter: blur(14px);
  border-bottom: 1px solid var(--t-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  transition: background-color 0.25s ease, border-color 0.25s ease;
}

.conv-heading {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 12px;
}

.conv-heading h2 {
  font-size: 1rem;
  font-weight: 650;
  color: var(--t-text);
  letter-spacing: -0.01em;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.model-chip {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex-shrink: 0;
  padding: 3px 10px;
  border-radius: 9999px;
  border: 1px solid var(--t-border);
  background: var(--t-surface-2);
  font-family: var(--font-mono);
  font-size: 0.72rem;
  color: var(--t-text-muted);
}

.model-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--t-ok-dot);
  box-shadow: 0 0 8px var(--t-ok-dot);
}

.controls {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
}

.key-select {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 0 6px 0 12px;
  height: 36px;
  border-radius: 9999px;
  border: 1px solid var(--t-border-strong);
  background: var(--t-surface);
  box-shadow: var(--t-shadow-card);
  font-size: 0.8rem;
  color: var(--t-text-muted);
  transition: border-color 0.2s, box-shadow 0.2s;
}

.key-select:hover {
  border-color: var(--t-border-accent);
}

.key-select:focus-within {
  border-color: var(--t-border-accent);
  box-shadow: 0 0 0 3px var(--t-ring);
}

.key-icon {
  color: var(--t-primary);
}

.key-select select {
  max-width: 220px;
  height: 100%;
  padding: 0 8px 0 2px;
  border: none;
  background: transparent;
  color: var(--t-text);
  font-family: inherit;
  font-size: 0.84rem;
  font-weight: 500;
  cursor: pointer;
  outline: none;
}

.key-select select option {
  background: var(--t-surface);
  color: var(--t-text);
}

.key-select select:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* 淺色 / 深色 切換開關 */
.theme-switch {
  display: flex;
  padding: 3px;
  gap: 2px;
  height: 36px;
  border-radius: 9999px;
  border: 1px solid var(--t-border-strong);
  background: var(--t-seg-bg);
}

.theme-btn {
  width: 30px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: 50%;
  background: transparent;
  color: var(--t-text-subtle);
  cursor: pointer;
  transition: all 0.25s cubic-bezier(0.16, 1, 0.3, 1);
}

.theme-btn:hover {
  color: var(--t-text);
}

.theme-btn.active {
  background: var(--t-surface);
  color: var(--t-primary);
  box-shadow: 0 2px 8px -2px rgba(15, 23, 42, 0.3);
}

.error-banner {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 12px 28px 0;
  padding: 10px 14px;
  border-radius: 12px;
  background: var(--t-err-bg);
  border: 1px solid var(--t-err-border);
  color: var(--t-err-fg);
  font-size: 0.86rem;
}

.error-banner span,
.warning-banner span {
  flex: 1;
}

.tier-confirm-panel {
  margin: 12px 24px 0;
  padding: 12px 16px;
  border-radius: 12px;
  background: var(--t-warn-bg);
  border: 1px solid var(--t-warn-border);
  color: var(--t-warn-fg);
  font-size: 0.84rem;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.tier-confirm-title {
  display: flex;
  align-items: center;
  gap: 8px;
}

.tier-confirm-list {
  margin: 0;
  padding-left: 20px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.tier-confirm-text {
  margin: 0;
}

.tier-confirm-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

.btn-tier-cancel,
.btn-tier-agree {
  padding: 6px 14px;
  border-radius: 8px;
  font-size: 0.82rem;
  font-weight: 600;
  cursor: pointer;
  border: 1px solid var(--t-warn-border);
}

.btn-tier-cancel {
  background: transparent;
  color: inherit;
}

.btn-tier-agree {
  background: var(--t-warn-dot);
  color: #fff;
  border-color: transparent;
}

.btn-tier-agree:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.warning-banner {
  margin: 12px 24px 0;
  padding: 10px 14px;
  border-radius: 12px;
  background: var(--t-warn-bg);
  border: 1px solid var(--t-warn-border);
  color: var(--t-warn-fg);
  font-size: 0.84rem;
  display: flex;
  align-items: center;
  gap: 10px;
}

.banner-close {
  display: flex;
  border: none;
  background: transparent;
  color: inherit;
  cursor: pointer;
  opacity: 0.7;
  border-radius: 6px;
  padding: 2px;
}

.banner-close:hover {
  opacity: 1;
  background: var(--t-hover-fill);
}

.banner-action-btn {
  border: 1px solid currentColor;
  background: transparent;
  color: inherit;
  border-radius: 8px;
  padding: 4px 10px;
  font-size: 0.78rem;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}

.banner-action-btn:hover {
  background: var(--t-hover-fill);
}

.messages-container {
  flex: 1;
  overflow-y: auto;
  padding: 20px 28px;
}

.thread {
  width: 100%;
  min-height: 100%;
  display: flex;
  flex-direction: column;
}

/* ───────── 空狀態 ───────── */
.empty-state {
  flex: 1;
  width: 100%;
  max-width: 820px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 20px 0 12px;
  animation: rise 0.5s cubic-bezier(0.16, 1, 0.3, 1);
}

.eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 12px;
  margin-bottom: 26px;
  border-radius: 9999px;
  border: 1px solid var(--t-border-accent);
  background: var(--t-primary-soft);
  color: var(--t-primary-text);
  font-family: var(--font-mono);
  font-size: 0.68rem;
  font-weight: 600;
  letter-spacing: 0.12em;
}

.eyebrow-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--t-primary);
  box-shadow: 0 0 10px var(--t-primary);
}

.hero-orb {
  position: relative;
  width: 76px;
  height: 76px;
  border-radius: 24px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #ffffff;
  background: var(--t-primary-grad);
  box-shadow: 0 18px 44px -10px var(--t-primary-shadow), inset 0 1px 0 rgba(255, 255, 255, 0.35);
  margin-bottom: 24px;
}

.hero-orb::before,
.hero-orb::after {
  content: '';
  position: absolute;
  border-radius: 30px;
  border: 1px solid var(--t-border-accent);
  pointer-events: none;
}

.hero-orb::before {
  inset: -9px;
  opacity: 0.55;
}

.hero-orb::after {
  inset: -19px;
  border-radius: 36px;
  opacity: 0.25;
}

.empty-state h3 {
  font-size: 1.9rem;
  font-weight: 750;
  letter-spacing: -0.025em;
  line-height: 1.25;
  background: var(--t-title-grad);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}

.empty-state p {
  margin-top: 10px;
  font-size: 0.96rem;
  color: var(--t-text-muted);
}

.suggestion-grid {
  margin-top: 36px;
  width: 100%;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.suggestion-card {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  padding: 16px 18px;
  text-align: left;
  font-family: inherit;
  border-radius: 18px;
  border: 1px solid var(--t-border);
  background: var(--t-surface);
  box-shadow: var(--t-shadow-card);
  color: var(--t-text);
  cursor: pointer;
  transition: transform 0.22s cubic-bezier(0.16, 1, 0.3, 1), border-color 0.2s, box-shadow 0.2s;
}

.suggestion-card:hover {
  transform: translateY(-3px);
  border-color: var(--t-border-accent);
  box-shadow: 0 18px 36px -16px var(--t-primary-shadow);
}

.s-icon {
  width: 38px;
  height: 38px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 12px;
}

.hue-blue .s-icon { background: var(--t-hue-blue-bg); color: var(--t-hue-blue-fg); }
.hue-violet .s-icon { background: var(--t-hue-violet-bg); color: var(--t-hue-violet-fg); }
.hue-green .s-icon { background: var(--t-hue-green-bg); color: var(--t-hue-green-fg); }
.hue-amber .s-icon { background: var(--t-hue-amber-bg); color: var(--t-hue-amber-fg); }

.s-text {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.s-title {
  font-size: 0.93rem;
  font-weight: 650;
}

.s-desc {
  font-size: 0.8rem;
  color: var(--t-text-muted);
  line-height: 1.45;
}

@keyframes rise {
  from { opacity: 0; transform: translateY(14px); }
  to { opacity: 1; transform: translateY(0); }
}

/* ───────── 輸入區 ───────── */
.chat-input-area {
  flex-shrink: 0;
  padding: 10px 28px 18px;
  background: linear-gradient(to top, var(--t-bg) 75%, transparent);
}

.input-wrapper {
  max-width: 960px;
  margin: 0 auto;
  padding: 12px 12px 10px 18px;
  border-radius: 22px;
  border: 1px solid var(--t-border-strong);
  background: var(--t-input-bg);
  box-shadow: var(--t-shadow-card);
  transition: border-color 0.2s, box-shadow 0.2s, background-color 0.25s;
}

.input-wrapper:focus-within {
  border-color: var(--t-border-accent);
  box-shadow: 0 0 0 4px var(--t-ring), var(--t-shadow-card);
}

.input-wrapper textarea {
  display: block;
  width: 100%;
  min-height: 28px;
  max-height: 200px;
  padding: 4px 0;
  border: none;
  background: transparent;
  color: var(--t-text);
  font-family: inherit;
  font-size: 0.97rem;
  line-height: 1.6;
  resize: none;
  outline: none;
}

.input-wrapper textarea::placeholder {
  color: var(--t-text-subtle);
}

.input-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 6px;
}

.input-hint {
  font-size: 0.72rem;
  color: var(--t-text-subtle);
}

.input-hint kbd {
  font-family: var(--font-mono);
  font-size: 0.68rem;
  padding: 1px 6px;
  border-radius: 5px;
  border: 1px solid var(--t-border-strong);
  background: var(--t-surface-2);
  color: var(--t-text-muted);
}

.send-btn,
.stop-btn {
  border: none;
  cursor: pointer;
  font-family: inherit;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: transform 0.2s cubic-bezier(0.16, 1, 0.3, 1), box-shadow 0.2s, opacity 0.2s;
}

.send-btn {
  width: 38px;
  height: 38px;
  border-radius: 50%;
  background: var(--t-primary-grad);
  color: var(--t-on-primary);
  box-shadow: 0 8px 18px -6px var(--t-primary-shadow), inset 0 1px 0 rgba(255, 255, 255, 0.3);
}

.send-btn:hover:not(:disabled) {
  transform: translateY(-1px) scale(1.05);
}

.send-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
  box-shadow: none;
}

.stop-btn {
  gap: 7px;
  height: 38px;
  padding: 0 16px;
  border-radius: 9999px;
  font-size: 0.84rem;
  font-weight: 600;
  color: var(--t-warn-fg);
  background: var(--t-warn-bg);
  border: 1px solid var(--t-warn-border);
}

.stop-btn:hover {
  transform: translateY(-1px);
}

@media (max-width: 1700px) {
  .chat-input-area {
    padding-right: 236px;
  }
}

@media (max-width: 900px) {
  .chat-input-area {
    padding: 10px 18px 72px;
  }
  .suggestion-grid {
    grid-template-columns: 1fr;
  }
  .model-chip {
    display: none;
  }
}

.pdf-workspace {
  position: relative;
  z-index: 1;
  margin: 0 28px 8px;
  padding: 14px 16px;
  max-height: 54vh;
  overflow-y: auto;
  border-radius: var(--radius-lg);
  background: var(--t-surface);
  border: 1px solid var(--t-border-strong);
  box-shadow: var(--t-shadow-card);
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.pdf-workspace-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.pdf-workspace-title {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 0.86rem;
  font-weight: 700;
  color: var(--t-text);
}

.pdf-collapse-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 9px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--t-border);
  background: var(--t-surface-2);
  color: var(--t-text-muted);
  font-family: inherit;
  font-size: 0.76rem;
  cursor: pointer;
}

.pdf-collapse-btn:hover {
  color: var(--t-text);
  border-color: var(--t-border-strong);
}

.input-bar-left {
  display: flex;
  align-items: center;
  gap: 10px;
}

.pdf-toggle-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 11px;
  border-radius: var(--radius-full);
  border: 1px solid var(--t-border-strong);
  background: var(--t-surface-2);
  color: var(--t-text-muted);
  font-family: inherit;
  font-size: 0.78rem;
  font-weight: 600;
  cursor: pointer;
  transition: border-color 0.2s, background-color 0.2s, color 0.2s;
}

.pdf-toggle-btn:hover:not(:disabled),
.pdf-toggle-btn.active {
  border-color: var(--t-border-accent);
  background: var(--t-primary-soft);
  color: var(--t-primary-text);
}

.pdf-toggle-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.chat-drop-overlay {
  position: absolute;
  inset: 12px;
  z-index: 30;
  border-radius: 20px;
  background: rgba(15, 23, 42, 0.72);
  backdrop-filter: blur(6px);
  border: 2px dashed var(--t-primary);
  display: flex;
  align-items: center;
  justify-content: center;
  pointer-events: none;
}

.chat-drop-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 24px 32px;
  border-radius: 16px;
  background: var(--t-surface);
  color: var(--t-text);
  box-shadow: var(--t-shadow-pop);
}

.chat-drop-box span {
  font-size: 0.8rem;
  color: var(--t-text-muted);
}

.composer-upload-bar,
.composer-pdf-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 7px 11px;
  margin-bottom: 8px;
  border-radius: 12px;
  background: var(--t-surface-2);
  border: 1px solid var(--t-border-strong);
  font-size: 0.8rem;
}

.composer-pdf-bar.scanned {
  background: var(--t-warn-bg);
  border-color: var(--t-warn-border);
  color: var(--t-warn-fg);
}

.composer-pdf-meta {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
  flex: 1;
}

.composer-pdf-name,
.composer-upload-name {
  font-weight: 600;
  color: var(--t-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.composer-pdf-stats,
.composer-upload-pct {
  font-size: 0.74rem;
  color: var(--t-text-muted);
  white-space: nowrap;
}

.composer-pdf-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.composer-more-btn,
.composer-cancel-upload-btn {
  padding: 3px 9px;
  border-radius: 9999px;
  border: 1px solid var(--t-border-strong);
  background: var(--t-surface);
  color: var(--t-primary-text);
  font-family: inherit;
  font-size: 0.72rem;
  font-weight: 600;
  cursor: pointer;
}

.composer-detach-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  border: none;
  background: transparent;
  color: var(--t-text-muted);
  cursor: pointer;
}

.composer-detach-btn:hover {
  background: var(--t-hover-fill);
  color: var(--t-text);
}

.pdf-icon {
  color: var(--t-primary);
  flex-shrink: 0;
}

.scanned-icon {
  color: var(--t-warn-fg);
  flex-shrink: 0;
}

.spin-icon {
  animation: spinAnim 0.9s linear infinite;
}

@keyframes spinAnim {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}
</style>
