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
  ImagePlus,
  Palette,
  Globe,
  Brain,
} from 'lucide-vue-next';
import MessageHistory, { ChatMessage } from '../components/MessageHistory.vue';
import StreamingMessage from '../components/StreamingMessage.vue';
import QuickActionBar from '../components/QuickActionBar.vue';
import ImageGenPanel from '../components/ImageGenPanel.vue';
import WebSearchPanel from '../components/WebSearchPanel.vue';
import { latestAnswerGroup, countedAnswers, isPdfAnswer, hasFileBlock, isImageGenMessage, MAX_ANSWERS_PER_QUESTION } from '../utils/answerGroups';
import { resolveRunTarget, resolveRegenerateTarget, type RunTarget } from '../utils/runTarget';
import ModelSelectorWidget from '../components/ModelSelectorWidget.vue';
import ConversationSidebar from '../components/ConversationSidebar.vue';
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
  estimateAttachment,
  fetchPdfActions,
  IMAGE_ACCEPT,
  MAX_IMAGES_PER_MESSAGE,
  parseApiErrorResponse,
  AttachmentApiError,
  type AttachmentItem,
  type PdfActionItem,
  type EstimateResponse,
  type StructuredErrorPayload,
} from '../api/attachments';
import { useTheme } from '../composables/useTheme';
import { useStreamSessions } from '../composables/useStreamSessions';
import { useConvBanners } from '../composables/useConvBanners';
import { usePdfComposerUpload } from '../composables/usePdfComposerUpload';
import { useImageAttachments, type PendingImage } from '../composables/useImageAttachments';
import { useConversations } from '../composables/useConversations';
import { useQuickReplies, quickReplyItemsOf } from '../composables/useQuickReplies';
import { useImageGeneration } from '../composables/useImageGeneration';
import { useWebSearch } from '../composables/useWebSearch';
import { useThinking } from '../composables/useThinking';
import { useChatModes } from '../composables/useChatModes';
import { isWebSearchErrorCode } from '../api/webSearch';
import type { QuickReplyItem } from '../api/quickReplies';

const emit = defineEmits<{
  (e: 'navigate-tab', tab: 'chat' | 'dashboard' | 'keys' | 'modes'): void;
}>();

interface APIKeyItem {
  id: number;
  alias: string;
  provider: string;
  billing_mode: string;
  base_url?: string | null;
}

// 目前對話；串流 session、橫幅與對話清單三個 composable 共用
const activeConvId = ref<number | null>(null);
// P-12：每個對話的串流 session 與錯誤／警告橫幅已抽到 composables（行為不變）
const {
  streamSessions,
  activeStream,
  isStreaming,
  isPdfRunning,
  displayedText,
  streamingReasoning,
  pdfStreamingProgress,
  streamingConvIds,
  startStreamSession,
  appendChunkToSession,
  appendReasoningToSession,
  finishStreamSession,
  removeStreamSession,
  releaseStreamSession,
  abortActiveStream,
  clearAllFlushTimers,
} = useStreamSessions(activeConvId);
const {
  globalErrorBanner,
  errorBanner,
  warningBanner,
  setConvError,
  setConvWarning,
  clearActiveError,
  clearActiveWarning,
} = useConvBanners(activeConvId);

// D-055（掃描 H2）：對話模式。還沒有對話時先記在這裡，新增對話時帶過去（用過就清掉）
const { modes: chatModes, loadModes: loadChatModes } = useChatModes();
const draftModeId = ref<number | null>(null);

// P-12 第 3 次：對話清單、每個對話的訊息與新增／改名／置頂／刪除／切換已抽到 useConversations（行為不變）
const {
  conversations,
  sidebarConversations,
  activeConvTitle,
  messagesByConv,
  messages,
  appendConvMessage,
  loadConversations,
  reloadConversationMessages,
  startNewConversation,
  createNewConversation,
  revealConversation,
  renameConversation,
  togglePinConversation,
  setConversationMode,
  deleteConversation,
  selectConversation,
} = useConversations({
  activeConvId,
  getStreamSession: (convId) => streamSessions.value[convId],
  clearGlobalError: () => {
    globalErrorBanner.value = '';
  },
  resetConversationUi: () => {
    showPdfPanel.value = false;
    resetPdfFlowState(true);
  },
  onConversationDeleted: (convId) => {
    cancelQuickReplies(convId);
    cancelImageGeneration(convId);
    removeStreamSession(convId);
    setConvError(convId, '');
    setConvWarning(convId, '');
  },
  onActiveMessagesLoaded: () => scrollToBottom(),
  getNewConversationModeId: () => {
    const id = draftModeId.value;
    draftModeId.value = null;
    return id;
  },
});

/** 目前對話使用的模式（null：不使用模式）；還沒有對話時是預先選好的模式 */
const activeModeId = computed<number | null>(() => {
  if (activeConvId.value === null) return draftModeId.value;
  return conversations.value.find((c) => c.id === activeConvId.value)?.mode_id ?? null;
});
const modeSwitching = ref(false);
async function onModeChange(event: Event) {
  const raw = (event.target as HTMLSelectElement).value;
  const modeId = raw === '' ? null : Number(raw);
  const convId = activeConvId.value;
  if (convId === null) {
    draftModeId.value = modeId;
    return;
  }
  modeSwitching.value = true;
  try {
    const err = await setConversationMode(convId, modeId);
    if (err) setConvError(convId, err);
  } finally {
    modeSwitching.value = false;
  }
}

// D-047：情境式快捷欄（模型建議的下一步按鈕）
const {
  quickReplyLoading,
  quickReplyErrors,
  requestQuickRepliesFor,
  cancelQuickReplies,
  cancelAllQuickReplies,
  clearQuickReplyError,
} = useQuickReplies({ messagesByConv });

// D-049：圖片生成（只接自架 OpenAI 相容生圖伺服器）
const {
  imageGenMode,
  imageGenSettings,
  imageGenRunning,
  imageGenReady,
  runImageGeneration,
  cancelImageGeneration,
  cancelAllImageGeneration,
} = useImageGeneration();
const isImageGenRunning = computed(
  () => activeConvId.value !== null && !!imageGenRunning.value[activeConvId.value]
);

// D-050：網頁搜尋（Tavily）。預設關閉，每則訊息手動開啟；搜尋成功送出後自動關閉
const {
  webSearchOn,
  webSearchStatus,
  webSearchReady,
  effectiveSearchKeyId,
  webSearchKeyId,
  webSearchRewrite,
  refreshWebSearchStatus,
  webSearchRequestOption,
} = useWebSearch();
/** 正在搜尋的對話（已送出、還沒收到 meta） */
// D-052 → D-059：「思考」開關（記在這台瀏覽器）。所有模型都可用：先向後端查目前模型能不能思考
// （後端只讀 LiteLLM／註冊表／自架伺服器的模型資訊，不發訊息測試），能思考才顯示；固定會思考的模型鎖定為「固定開」。
const { thinkingOn, toggleThinking, thinkingSupported, thinkingLocked, refreshThinkingSupport } = useThinking();
const showThinkingToggle = computed(() => thinkingSupported.value && !imageGenMode.value);
/** 按鈕顯示的狀態：固定會思考的模型一律算「開」 */
const thinkingShownOn = computed(() => thinkingLocked.value || thinkingOn.value);
const thinkingToggleTitle = computed(() => {
  if (thinkingLocked.value) return '這個模型一定會先思考（無法關閉）；思考過程有回傳時會顯示，開始回答後自動收起';
  return thinkingOn.value
    ? '模型會先思考再回答（較慢，思考也算輸出 Token）；思考過程有回傳時會顯示，開始回答後自動收起。按一下關閉'
    : '不另外要求模型思考（有些模型仍會在內部思考，但不一定顯示）。按一下開啟';
});
/**
 * 送出時帶使用者的偏好；後端會再判斷該模型能不能思考、要送什麼參數（不支援的模型忽略），
 * 所以「換模型再跑」等用別的模型的動作也不用在前端另外判斷。
 */
function thinkingOption(): { thinking: true } | Record<string, never> {
  return thinkingOn.value ? { thinking: true } : {};
}

const webSearchPendingConvs = ref<Record<number, boolean>>({});
const isWebSearching = computed(
  () => activeConvId.value !== null && !!webSearchPendingConvs.value[activeConvId.value]
);
function setWebSearchPending(convId: number, on: boolean) {
  const next = { ...webSearchPendingConvs.value };
  if (on) next[convId] = true;
  else delete next[convId];
  webSearchPendingConvs.value = next;
}

/** 目前對話最新一輪的回答組（D-048：同一個問題可能有多份回答） */
const latestGroup = computed(() => latestAnswerGroup(messages.value));

/**
 * 快捷欄的建議跟著最新一輪的回答（只看已完成的）：
 * 優先用「後續用這份」那份已有的建議，其次同組任何一份已有的建議，再來是正在產生建議的那份，最後是後續用的那份。
 */
const lastCompletedAssistant = computed<ChatMessage | null>(() => {
  const g = latestGroup.value;
  if (!g) return null;
  const completed = g.answers.filter((a) => a.status === 'completed');
  if (completed.length === 0) return null;
  const withItems =
    completed.find((a) => a.id === g.contextAnswerId && quickReplyItemsOf(a).length > 0) ??
    completed.find((a) => quickReplyItemsOf(a).length > 0);
  if (withItems) return withItems;
  const loadingId = activeConvId.value !== null ? quickReplyLoading.value[activeConvId.value] : null;
  return (
    completed.find((a) => a.id === loadingId) ??
    completed.find((a) => a.id === g.contextAnswerId) ??
    completed[completed.length - 1]
  );
});
const quickReplyItems = computed(() => quickReplyItemsOf(lastCompletedAssistant.value));
const quickReplyIsLoading = computed(
  () =>
    activeConvId.value !== null &&
    lastCompletedAssistant.value !== null &&
    quickReplyLoading.value[activeConvId.value] === lastCompletedAssistant.value.id
);
const quickReplyError = computed(() =>
  activeConvId.value !== null && lastCompletedAssistant.value ? quickReplyErrors.value[activeConvId.value] || '' : ''
);
const showQuickReplyBar = computed(
  () =>
    !isStreaming.value &&
    lastCompletedAssistant.value !== null &&
    (quickReplyItems.value.length > 0 || quickReplyIsLoading.value || !!quickReplyError.value)
);

function onQuickReplyPick(item: QuickReplyItem) {
  applySuggestion(item.prompt);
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
// 左側對話紀錄是否收合（狀態由 ConversationSidebar 記在 localStorage，載入時回報）
const sidebarCollapsed = ref(false);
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
  /** D-048：重跑／重新生成／編輯被要求同意時，按「同意並送出」改為重送那個動作 */
  retry?: () => void;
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
  if (pending.retry) {
    pending.retry();
    return;
  }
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
  if (pending.retry) return;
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

// ---- D-046（模組 D）：輸入框附圖（貼上、拖放、按鈕），只送本次訊息的圖片 ----
const imageFileInputEl = ref<HTMLInputElement | null>(null);
const {
  pendingImages,
  readyImages,
  isUploadingImages,
  visionInfo,
  visionChecking,
  visionError,
  visionBlocked,
  addImageFiles,
  removeImage,
  takeReadyImages,
  restoreImages,
  clearImages,
  onComposerPaste,
  refreshVision,
  setSelfHostedVisionFlag,
} = useImageAttachments({
  activeConvId,
  ensureConversation: () => createNewConversation(),
  setError: (convId, msg) => setConvError(convId, msg),
  getVisionTarget: () => {
    const { effectiveApiKeyId, trimmedCustomBaseUrl } = getRequestKeyContext();
    return { model: selectedModel.value, apiKeyId: effectiveApiKeyId, baseUrl: trimmedCustomBaseUrl };
  },
});

function triggerImagePicker() {
  if (isStreaming.value || pendingImages.value.length >= MAX_IMAGES_PER_MESSAGE) return;
  imageFileInputEl.value?.click();
}

function onImageInputChange(evt: Event) {
  const input = evt.target as HTMLInputElement;
  const files = Array.from(input.files ?? []);
  input.value = '';
  if (files.length > 0) addImageFiles(files);
}

async function onSelfHostedVisionToggle(evt: Event) {
  await setSelfHostedVisionFlag((evt.target as HTMLInputElement).checked);
}

// 有附圖時才查詢模型能否看圖（換模型、金鑰或自架網址時重查）；沒附圖不多打 API
watch(
  [() => pendingImages.value.length > 0, selectedModel, selectedKeyId, customBaseUrl],
  ([hasImages]) => {
    if (hasImages) refreshVision();
  }
);

// 切換對話時丟掉尚未送出的圖片（已上傳的檔案隨對話保存，刪除對話時一併刪除）。
// 從「沒有對話」到「剛建立的對話」（附圖時自動建立）不清，否則剛加入的圖會被清掉。
watch(activeConvId, (_newId, oldId) => {
  if (oldId !== null) clearImages();
});

// ---- 輸入框直覺式 PDF 上傳與夾帶生成狀態（P-12：上傳與拖放邏輯已抽到 usePdfComposerUpload，行為不變） ----
const pdfUploadZoneRef = ref<InstanceType<typeof PdfUploadZone> | null>(null);
const {
  composerAttachment,
  composerUploadState,
  composerUploadProgress,
  composerUploadingFilename,
  isChatDragOver,
  onChatDragEnter,
  onChatDragOver,
  onChatDragLeave,
  onChatDrop,
  cancelComposerUpload,
  detachComposerAttachment,
} = usePdfComposerUpload({
  activeConvId,
  ensureConversation: () => createNewConversation(),
  clearErrors: (convId) => {
    setConvError(convId, '');
    globalErrorBanner.value = '';
  },
  setError: (convId, msg) => setConvError(convId, msg),
  onUploaded: onComposerPdfUploaded,
  isPdfPanelOpen: () => showPdfPanel.value,
  canUploadToPanel: () => !(isStreaming.value || isPdfRunning.value),
  uploadToPanel: (file) => {
    pdfUploadZoneRef.value?.uploadFile(file);
  },
  canQuickUpload: () => !(isStreaming.value || isEstimating.value),
  onImageFiles: (files) => {
    if (isStreaming.value) return;
    addImageFiles(files);
  },
});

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

// 輸入框快速上傳成功後：加入 PDF 清單、設為目前檔案、重設預估狀態，並把焦點移回輸入框
function onComposerPdfUploaded(uploaded: AttachmentItem) {
  selectedAttachment.value = uploaded;
  const existsIdx = pdfAttachments.value.findIndex(a => a.id === uploaded.id);
  pdfAttachments.value =
    existsIdx >= 0
      ? pdfAttachments.value.map((a, idx) => (idx === existsIdx ? uploaded : a))
      : [...pdfAttachments.value, uploaded];
  resetPdfFlowState(false);
  nextTick(() => {
    textareaEl.value?.focus();
  });
}

watch([selectedKeyId, selectedModel, customBaseUrl], () => {
  if (currentEstimate.value) {
    estimateStale.value = true;
  }
});

// D-059：換模型、金鑰、自架網址（或金鑰清單載入完成）時，重新查目前模型能不能思考
watch(
  [selectedModel, selectedKeyId, customBaseUrl, keys],
  () => {
    const { effectiveApiKeyId, trimmedCustomBaseUrl } = getRequestKeyContext();
    void refreshThinkingSupport({
      model: selectedModel.value,
      apiKeyId: effectiveApiKeyId,
      baseUrl: trimmedCustomBaseUrl,
    });
  },
  { immediate: true }
);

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
  // D-042：OCR 進行中不收合工作區（收合會中止 OCR）
  if (showPdfPanel.value && isPdfOcrRunning.value) return;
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

// D-042：OCR 完成（或視覺模型保存部分頁面）後，以最新分析結果取代目前附件並重設預估
const isPdfOcrRunning = ref(false);
const ocrKeyContext = computed(() => getRequestKeyContext());

function onPdfOcrRunning(running: boolean) {
  isPdfOcrRunning.value = running;
}

function onPdfOcrUpdated(att: AttachmentItem) {
  pdfAttachments.value = pdfAttachments.value.map(a => (a.id === att.id ? att : a));
  if (selectedAttachment.value?.id === att.id) {
    selectedAttachment.value = att;
    resetPdfFlowState(false);
  }
  if (composerAttachment.value?.id === att.id) {
    composerAttachment.value = att;
  }
  void autoEstimateSummaryAfterOcr(att);
}

// P3-12：OCR 完成、文件已可處理時，自動計算「摘要」的預估卡（只預估，不呼叫模型；仍需使用者按確認）
async function autoEstimateSummaryAfterOcr(att: AttachmentItem) {
  if (!att.analysis || att.analysis.is_scanned_suspected) return;
  const { effectiveApiKeyId, trimmedCustomBaseUrl } = getRequestKeyContext();
  if (!effectiveApiKeyId && !trimmedCustomBaseUrl) return;
  try {
    const actions = await fetchPdfActions();
    const summary = actions.find(a => a.id === 'summary');
    if (!summary || selectedAttachment.value?.id !== att.id || selectedAction.value) return;
    const params: Record<string, string> = {};
    for (const p of summary.params || []) {
      params[p.name] = p.default ?? p.options?.[0] ?? '';
    }
    await onSelectPdfAction({ action: summary, params });
  } catch {
    // 取不到功能清單時不影響 OCR 結果，使用者仍可手動點選快速功能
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
      } else if (
        ['ACTION_PARAM_INVALID', 'ACTION_DOC_TOO_LONG', 'RETRIEVAL_NO_MATCH', 'EMBEDDING_NOT_READY'].includes(err.code)
      ) {
        // P3-02：長文件問答找不到相關段落或本機模型未就緒時，提示顯示在問題輸入框旁（問答不停用，可換個問法）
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
          // D-057：訊息已寫入、後端已命名：新對話這時才出現在左側清單
          void revealConversation(targetConvId);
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
        onReasoning: (data) => {
          // D-052：思考過程（正式回答開始後畫面自動收起）
          appendReasoningToSession(targetConvId, data.text);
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
      // D-055（掃描 H3）：沒有收到 done 就結束，不能當成完成：標成失敗並提示可能不完整
      const finalText = finishStreamSession(targetConvId);
      const interruptedError: StructuredErrorPayload =
        streamErrorPayload ??
        normalizeSseErrorPayload(
          {
            error: {
              code: 'STREAM_INTERRUPTED',
              message: '連線中斷，回覆可能沒有完成（沒有收到結束訊號）',
            },
          },
          lastProgressSnapshot.phase,
          lastProgressSnapshot.index
        );
      if (!streamErrorPayload) setConvError(targetConvId, STREAM_INTERRUPTED_MESSAGE);
      await reloadConversationMessages(targetConvId);
      syncReloadedAssistantPdfState(
        targetConvId,
        receivedMeta,
        'failed',
        finalText,
        receivedUsage,
        lastProgressSnapshot,
        interruptedError
      );
      void reloadUntilSettled(targetConvId);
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
      void reloadUntilSettled(targetConvId);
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
    releaseStreamSession(targetConvId, session);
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

async function loadKeys() {
  try {
    const res = await fetch('/api/keys');
    if (res.ok) {
      const list = await res.json();
      // D-050：Tavily 金鑰只用於網頁搜尋，不放進對話的金鑰選單
      keys.value = Array.isArray(list)
        ? list.filter((k: APIKeyItem) => String(k?.provider || '').toLowerCase() !== 'tavily')
        : [];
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

async function sendWithComposerAttachment(att: AttachmentItem, text: string) {
  if (isEstimating.value || isStreaming.value) return;
  if (!activeConvId.value) {
    await createNewConversation();
    if (!activeConvId.value) return;
  }
  const targetConvId = activeConvId.value;

  if (att.analysis?.is_scanned_suspected) {
    selectedAttachment.value = att;
    setConvError(targetConvId, '此檔案疑似掃描型 PDF（無足夠可抽取文字），請先在 PDF 工作區執行 OCR 文字辨識，完成後即可送出。');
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

/**
 * D-049：「生圖」開啟時，輸入框的文字就是提示詞。
 * 本機生成不計費，所以按發送就直接生成（不另外跳確認）；完成或失敗後重新載入訊息（失敗會顯示錯誤卡）。
 */
async function sendImageGeneration() {
  const text = inputText.value.trim();
  if (!text || isStreaming.value || isEstimating.value || isImageGenRunning.value) return;
  if (composerAttachment.value || pendingImages.value.length > 0) {
    if (activeConvId.value) setConvError(activeConvId.value, '生圖時不能附 PDF 或圖片，請先移除附件。');
    return;
  }
  if (!activeConvId.value) {
    await createNewConversation();
    if (!activeConvId.value) return;
  }
  const targetConvId = activeConvId.value;
  if (streamSessions.value[targetConvId]?.isStreaming || imageGenRunning.value[targetConvId]) return;
  if (!imageGenReady.value) {
    setConvError(targetConvId, '請先在生圖面板填好生圖網址與模型名稱。');
    return;
  }
  setConvError(targetConvId, '');
  cancelQuickReplies(targetConvId);
  clearQuickReplyError(targetConvId);

  inputText.value = '';
  nextTick(autoResize);
  // 樂觀顯示提示詞（重新載入後換成資料庫裡的那則）
  appendConvMessage(targetConvId, {
    id: -Date.now(),
    conversation_id: targetConvId,
    role: 'user',
    status: 'completed',
    content_blocks: [{ type: 'text', text }],
    metadata: { image_generation: { size: imageGenSettings.value.size } },
    created_at: new Date().toISOString(),
  });
  scrollToBottom();

  const outcome = await runImageGeneration(targetConvId, text);
  // D-057：提示詞已寫入（後端已用提示詞命名）：新對話這時才出現在左側清單
  if (outcome.ok || outcome.messagesWritten) void revealConversation(targetConvId);
  await reloadConversationMessages(targetConvId);
  if (!outcome.ok && !outcome.aborted && !outcome.messagesWritten) {
    // 檢查沒過（訊息沒有寫入）：顯示原因並把提示詞放回輸入框
    setConvError(targetConvId, outcome.message);
    if (!inputText.value.trim() && activeConvId.value === targetConvId) {
      inputText.value = text;
      nextTick(autoResize);
    }
  }
  loadConversations();
  scrollToBottom();
}

function toggleImageGenMode() {
  imageGenMode.value = !imageGenMode.value;
  // 生圖與搜尋不能同時開
  if (imageGenMode.value) webSearchOn.value = false;
}

function toggleWebSearch() {
  webSearchOn.value = !webSearchOn.value;
  if (webSearchOn.value) {
    imageGenMode.value = false;
    void refreshWebSearchStatus();
  }
}

function stopImageGeneration() {
  if (activeConvId.value !== null) cancelImageGeneration(activeConvId.value);
}

async function sendMessage() {
  if (imageGenMode.value) {
    await sendImageGeneration();
    return;
  }
  const text = inputText.value.trim();
  if (isStreaming.value || isEstimating.value) return;
  const hasImages = readyImages.value.length > 0;
  if (composerAttachment.value) {
    if (hasImages) {
      if (activeConvId.value) setConvError(activeConvId.value, 'PDF 與圖片請分開送出：請先移除其中一種附件。');
      return;
    }
    await sendWithComposerAttachment(composerAttachment.value, text);
    return;
  }
  if (isUploadingImages.value) return;
  if (!text && !hasImages) return;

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
  // D-050：開了搜尋就要有文字（搜尋關鍵字）
  const searchOption = webSearchRequestOption();
  if (searchOption && !text) {
    setConvError(targetConvId, '開啟搜尋時要輸入文字問題（只附圖片不能搜尋），或關閉搜尋再送。');
    return;
  }
  if (hasImages && visionBlocked.value) {
    setConvError(
      targetConvId,
      visionInfo.value?.custom_endpoint
        ? `模型「${selectedModel.value}」尚未標記為支援看圖，請在附圖區勾選「這個模型支援看圖」，或移除圖片。`
        : `模型「${selectedModel.value}」不能看圖，請改選支援看圖的模型，或移除圖片。`
    );
    return;
  }

  // D-047：送出新訊息時中止上一則回覆還在產生的建議
  cancelQuickReplies(targetConvId);
  clearQuickReplyError(targetConvId);

  // D-046：本次要送的圖片（只帶 attachment_id 與檔名，#7）；送出被擋時放回附圖區
  const sentImages: PendingImage[] = takeReadyImages();
  const imageBlocks = sentImages.map((p) => ({
    type: 'image' as const,
    attachment_id: p.attachment!.id,
    filename: p.attachment!.original_filename,
  }));
  const requestBlocks: Array<Record<string, unknown>> = [
    ...(text ? [{ type: 'text', text }] : []),
    ...imageBlocks,
  ];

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
    content_blocks: [
      ...(text ? [{ type: 'text', text }] : []),
      ...imageBlocks.map((b, i) => ({ ...b, preview_url: sentImages[i].previewUrl })),
    ],
    created_at: new Date().toISOString(),
  };
  const session = startStreamSession(targetConvId, {
    modelName: sendModel,
    isPdfRunning: false,
    pendingUserMsg: tempUserMsg,
  });
  if (searchOption) setWebSearchPending(targetConvId, true);

  appendConvMessage(targetConvId, tempUserMsg);
  if (activeConvId.value === targetConvId) {
    scrollToBottom();
  }

  try {
    const { trimmedCustomBaseUrl, effectiveApiKeyId } = getRequestKeyContext();

    const gotDone = await fetchSSE(
      `/api/conversations/${targetConvId}/chat`,
      {
        content_blocks: requestBlocks,
        api_key_id: effectiveApiKeyId,
        model: sendModel,
        base_url: trimmedCustomBaseUrl || undefined,
        ...(confirmTiered ? { confirm_tiered_pricing: true } : {}),
        ...(searchOption ? { web_search: searchOption } : {}),
        ...thinkingOption(),
      },
      {
        onMeta: (metaData) => {
          session.receivedMeta = metaData;
          // D-057：訊息已寫入、後端已依第一則訊息命名：新對話這時才出現在左側清單
          void revealConversation(targetConvId);
          if (searchOption) {
            // 搜尋成功、訊息已建立：搜尋關回去（每則訊息手動開啟），更新本月次數
            setWebSearchPending(targetConvId, false);
            webSearchOn.value = false;
            void refreshWebSearchStatus();
          }
        },
        onReasoning: (data) => {
          // D-052：思考過程（正式回答開始後畫面自動收起）
          appendReasoningToSession(targetConvId, data.text);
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
        onWarning: (warnData) => {
          setConvWarning(targetConvId, warnData?.message || `[${warnData?.code || 'WARNING'}] 額度警示`);
        },
        onError: (errData) => {
          const err = errData?.error;
          const upstream = err?.upstream_message ? `：${err.upstream_message}` : '';
          setConvError(targetConvId, `[${err?.code || 'ERROR'}] ${err?.message || '發生錯誤'}${upstream}`);
        },
        onDone: async (doneData) => {
          finishStreamSession(targetConvId);
          // 重新載入清單與該對話專屬訊息（絕不誤寫入目前切換中的其他對話）
          await loadConversations();
          await reloadConversationMessages(targetConvId);
          // D-047：回覆完成後請模型建議下一步（關閉時不呼叫；失敗只在快捷欄顯示一行）
          const assistantId = session.receivedMeta?.assistant_message_id;
          if (doneData?.status === 'completed' && typeof assistantId === 'number') {
            void requestQuickRepliesFor(targetConvId, assistantId, {
              model: sendModel,
              apiKeyId: effectiveApiKeyId,
              baseUrl: trimmedCustomBaseUrl,
            });
          }
        },
      },
      session.abortController.signal
    );
    if (gotDone === false) {
      // D-055：串流結束卻沒有 done：不能當成功，提示可能不完整並載入資料庫裡的實際狀態
      setConvError(targetConvId, STREAM_INTERRUPTED_MESSAGE);
      finishStreamSession(targetConvId);
      await loadConversations();
      await reloadConversationMessages(targetConvId);
      void reloadUntilSettled(targetConvId);
    }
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
    // D-046：訊息尚未建立（例如模型不能看圖、階梯價待同意）時把圖片放回附圖區，改設定後可再送
    if (err?.name !== 'AbortError' && !session.receivedMeta && activeConvId.value === targetConvId) {
      restoreImages(sentImages);
      // D-050：搜尋沒成功（沒有 Tavily 金鑰、額度用完等），訊息沒建立：文字放回輸入框，搜尋維持開啟
      if (isWebSearchErrorCode(err?.errorCode) && !inputText.value.trim()) {
        inputText.value = text;
        nextTick(autoResize);
      }
    }
    if (searchOption && !session.receivedMeta) void refreshWebSearchStatus();
    finishStreamSession(targetConvId);
    await reloadConversationMessages(targetConvId);
    // D-055：停止後等後端把回覆寫成 aborted（不然快捷欄的重新生成會暫時消失）
    if (err?.name === 'AbortError') void reloadUntilSettled(targetConvId);
  } finally {
    setWebSearchPending(targetConvId, false);
    releaseStreamSession(targetConvId, session);
  }
}

// ---- D-048：換模型再跑、重新生成、編輯訊息、後續用這份 ----
const showRerunMenu = ref(false);
const rerunMenuError = ref('');
const editingMessageId = ref<number | null>(null);
const editDraft = ref('');

/** 最新一輪是不是 PDF 功能的回覆（要走 PDF 工作區的預估確認，不能從這裡重跑） */
const latestGroupIsPdf = computed(() => {
  const g = latestGroup.value;
  if (!g) return false;
  if (g.answers.some(isPdfAnswer)) return true;
  const list = messages.value;
  const firstIdx = list.findIndex((m) => m.id === g.answers[0].id);
  const question = firstIdx > 0 ? list[firstIdx - 1] : null;
  return !!question && question.role === 'user' && hasFileBlock(question);
});
/** D-049：最新一輪是生圖的結果（要用「生圖」重新產生，不能換模型再跑） */
const latestGroupIsImageGen = computed(() => !!latestGroup.value && latestGroup.value.answers.some(isImageGenMessage));
const latestAnswerCount = computed(() => (latestGroup.value ? countedAnswers(latestGroup.value) : 0));
const canRerunLatest = computed(
  () =>
    !isStreaming.value &&
    !isEstimating.value &&
    latestGroup.value !== null &&
    !latestGroupIsPdf.value &&
    !latestGroupIsImageGen.value &&
    !isImageGenRunning.value &&
    !latestGroup.value.answers.some((a) => a.status === 'streaming')
);
/** D-051：快捷欄的「重新生成」針對最新一輪後續用的那份回答（只有一份時就是它） */
const regenerateTarget = computed<ChatMessage | null>(() => {
  const g = latestGroup.value;
  if (!g || !canRerunLatest.value) return null;
  return g.answers.find((a) => a.id === g.contextAnswerId) ?? g.answers[g.answers.length - 1] ?? null;
});
function onRegenerateLatest() {
  if (regenerateTarget.value) onRegenerate(regenerateTarget.value);
}
const showQuickActionBar = computed(() => canRerunLatest.value || showQuickReplyBar.value);
/** D-051：快捷欄（固定放在最新回答下方）用到的資料 */
const quickActionBarProps = computed(() => ({
  canRerun: canRerunLatest.value,
  canRegenerate: regenerateTarget.value !== null,
  regenerateModel: regenerateTarget.value?.model || '',
  showRerunMenu: showRerunMenu.value,
  currentModel: selectedModel.value,
  currentBaseUrl: customBaseUrl.value.trim(),
  keys: keys.value,
  answerCount: latestAnswerCount.value,
  maxAnswers: MAX_ANSWERS_PER_QUESTION,
  rerunError: rerunMenuError.value,
  showQuickReplies: showQuickReplyBar.value,
  loading: quickReplyIsLoading.value,
  error: quickReplyError.value,
  items: quickReplyItems.value,
}));

watch(activeConvId, () => {
  showRerunMenu.value = false;
  editingMessageId.value = null;
  editDraft.value = '';
});

function toggleRerunMenu() {
  rerunMenuError.value = '';
  showRerunMenu.value = !showRerunMenu.value;
}

function onRerunConfirm(model: string, baseUrl: string) {
  const g = latestGroup.value;
  if (!g) return;
  const res = resolveRunTarget(model, baseUrl, keys.value, selectedKeyId.value);
  if (!res.ok) {
    rerunMenuError.value = res.error;
    return;
  }
  showRerunMenu.value = false;
  rerunMenuError.value = '';
  void runAnswerAction({ kind: 'rerun', messageId: g.answers[g.answers.length - 1].id, target: res.target });
}

function onRegenerate(msg: ChatMessage) {
  if (activeConvId.value === null) return;
  const res = resolveRegenerateTarget(msg, keys.value, selectedKeyId.value, customBaseUrl.value);
  if (!res.ok) {
    setConvError(activeConvId.value, res.error);
    return;
  }
  void runAnswerAction({ kind: 'regenerate', messageId: msg.id, target: res.target });
}

function onStartEdit(msg: ChatMessage) {
  showRerunMenu.value = false;
  editingMessageId.value = msg.id;
  editDraft.value = (msg.content_blocks || [])
    .filter((b) => b.type === 'text')
    .map((b) => b.text || '')
    .join('\n');
}

function onCancelEdit() {
  editingMessageId.value = null;
  editDraft.value = '';
}

function onSubmitEdit(msg: ChatMessage, text: string) {
  if (activeConvId.value === null) return;
  if (!selectedKeyId.value && !customBaseUrl.value.trim()) {
    setConvError(activeConvId.value, '請先在上方選擇可用的 API Key，或於右下角「自架 API」設定自架端點位置');
    return;
  }
  const { trimmedCustomBaseUrl, effectiveApiKeyId } = getRequestKeyContext();
  void runAnswerAction({
    kind: 'edit',
    messageId: msg.id,
    text,
    target: { model: selectedModel.value, apiKeyId: effectiveApiKeyId, baseUrl: trimmedCustomBaseUrl },
  });
}

async function onUseAsContext(msg: ChatMessage) {
  const convId = activeConvId.value;
  if (convId === null) return;
  try {
    const res = await fetch(`/api/conversations/${convId}/messages/${msg.id}/use-as-context`, { method: 'POST' });
    if (!res.ok) {
      let detail: any = null;
      try {
        detail = await res.json();
      } catch {
        // ignore
      }
      setConvError(convId, detail?.detail?.error?.message || `無法切換後續使用的回答（HTTP ${res.status}）`);
      return;
    }
    await reloadConversationMessages(convId);
  } catch (err: any) {
    setConvError(convId, err?.message || '連線錯誤');
  }
}

type AnswerAction =
  | { kind: 'rerun'; messageId: number; target: RunTarget }
  | { kind: 'regenerate'; messageId: number; target: RunTarget }
  | { kind: 'edit'; messageId: number; text: string; target: RunTarget };

/** 後端確認寫入後（收到 meta）才更新畫面：被取代的訊息先從畫面拿掉，避免串流時新舊並存 */
function applyAnswerActionLocally(convId: number, action: AnswerAction, userMessageId: number) {
  const list = messagesByConv.value[convId] || [];
  let next = list;
  if (action.kind === 'regenerate') {
    next = list.filter((m) => m.id !== action.messageId);
  } else if (action.kind === 'edit') {
    const idx = list.findIndex((m) => m.id === action.messageId);
    if (idx >= 0) {
      const old = list[idx];
      const images = (old.content_blocks || []).filter((b) => b.type === 'image');
      next = [
        ...list.slice(0, idx),
        {
          ...old,
          id: userMessageId,
          content_blocks: [...(action.text ? [{ type: 'text', text: action.text }] : []), ...images],
          metadata: { edited_from: old.id },
        },
      ];
    }
    editingMessageId.value = null;
    editDraft.value = '';
  }
  if (next !== list) {
    messagesByConv.value = { ...messagesByConv.value, [convId]: next };
  }
}

async function runAnswerAction(action: AnswerAction, confirmTiered = false) {
  if (isStreaming.value || isEstimating.value) return;
  const targetConvId = activeConvId.value;
  if (targetConvId === null) return;
  if (streamSessions.value[targetConvId]?.isStreaming) return;

  cancelQuickReplies(targetConvId);
  clearQuickReplyError(targetConvId);
  clearTierConfirm(targetConvId);
  setConvError(targetConvId, '');
  setConvWarning(targetConvId, '');
  globalErrorBanner.value = '';

  const { model, apiKeyId, baseUrl } = action.target;
  const body: Record<string, unknown> = {
    model,
    api_key_id: apiKeyId ?? undefined,
    base_url: baseUrl || undefined,
    ...(action.kind === 'edit' ? { text: action.text } : {}),
    ...(confirmTiered ? { confirm_tiered_pricing: true } : {}),
    ...thinkingOption(),
  };
  const session = startStreamSession(targetConvId, { modelName: model, isPdfRunning: false });
  if (activeConvId.value === targetConvId) {
    scrollToBottom();
  }

  try {
    const gotDone = await fetchSSE(
      `/api/conversations/${targetConvId}/messages/${action.messageId}/${action.kind}`,
      body,
      {
        onMeta: (metaData) => {
          session.receivedMeta = metaData;
          applyAnswerActionLocally(targetConvId, action, metaData.user_message_id);
        },
        onReasoning: (data) => {
          // D-052：思考過程（正式回答開始後畫面自動收起）
          appendReasoningToSession(targetConvId, data.text);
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
        onWarning: (warnData) => {
          setConvWarning(targetConvId, warnData?.message || `[${warnData?.code || 'WARNING'}] 額度警示`);
        },
        onError: (errData) => {
          const err = errData?.error;
          const upstream = err?.upstream_message ? `：${err.upstream_message}` : '';
          setConvError(targetConvId, `[${err?.code || 'ERROR'}] ${err?.message || '發生錯誤'}${upstream}`);
        },
        onDone: async (doneData) => {
          finishStreamSession(targetConvId);
          await loadConversations();
          await reloadConversationMessages(targetConvId);
          // 編輯後的新回答照常產生下一步建議；重新生成只在新那份接手「後續用這份」時產生；重跑不產生（省一次呼叫）
          const assistantId = session.receivedMeta?.assistant_message_id;
          if (doneData?.status === 'completed' && typeof assistantId === 'number' && action.kind !== 'rerun') {
            const g = latestAnswerGroup(messagesByConv.value[targetConvId] || []);
            if (action.kind === 'edit' || g?.contextAnswerId === assistantId) {
              void requestQuickRepliesFor(targetConvId, assistantId, { model, apiKeyId, baseUrl });
            }
          }
        },
      },
      session.abortController.signal
    );
    if (gotDone === false) {
      // D-055：串流結束卻沒有 done：提示可能不完整並載入資料庫裡的實際狀態
      setConvError(targetConvId, STREAM_INTERRUPTED_MESSAGE);
      finishStreamSession(targetConvId);
      await loadConversations();
      await reloadConversationMessages(targetConvId);
      void reloadUntilSettled(targetConvId);
    }
  } catch (err: any) {
    if (err.name === 'AbortError') {
      console.log('使用者手動中止生成');
    } else if (err.errorCode === 'TIERED_PRICE_CONFIRM_REQUIRED') {
      // D-034：尚未寫入、未呼叫模型；按「同意並送出」才會重送這個動作
      pendingTierConfirms.value = {
        ...pendingTierConfirms.value,
        [targetConvId]: {
          text: '',
          model,
          keyId: apiKeyId,
          detail: (err.errorDetail?.details as Record<string, any>) ?? null,
          message: err.errorDetail?.message || err.message || '本次輸入超過長上下文門檻，將改用階梯價',
          retry: () => void runAnswerAction(action, true),
        },
      };
    } else {
      setConvError(targetConvId, err.message || '連線錯誤');
    }
    finishStreamSession(targetConvId);
    await reloadConversationMessages(targetConvId);
    if (err?.name === 'AbortError') void reloadUntilSettled(targetConvId);
  } finally {
    releaseStreamSession(targetConvId, session);
  }
}

function stopGeneration() {
  abortActiveStream();
}

/**
 * D-055（掃描 H1）：按「停止生成」或連線中斷後，後端在背景把回覆寫成 aborted（D-054），
 * 前端第一次重新載入時可能還讀到 streaming（快捷欄的「重新生成」「換模型再跑」會因此消失）。
 * 這裡每 300 毫秒再載入一次，最多約 3 秒，直到這個對話沒有 streaming 的回覆為止。
 */
const SETTLE_RELOAD_INTERVAL_MS = 300;
const SETTLE_RELOAD_MAX_TRIES = 10;
async function reloadUntilSettled(convId: number) {
  for (let i = 0; i < SETTLE_RELOAD_MAX_TRIES; i += 1) {
    if (streamSessions.value[convId]?.isStreaming) return; // 已經開始新的一輪
    const list = messagesByConv.value[convId] || [];
    if (!list.some((m) => m.role === 'assistant' && m.status === 'streaming')) return;
    await new Promise((resolve) => setTimeout(resolve, SETTLE_RELOAD_INTERVAL_MS));
    if (streamSessions.value[convId]?.isStreaming) return;
    await reloadConversationMessages(convId);
  }
}

/** D-055（掃描 H3）：串流結束卻沒有收到 done（連線中途斷了、後端出錯）時顯示的說明 */
const STREAM_INTERRUPTED_MESSAGE =
  '[STREAM_INTERRUPTED] 連線中斷，回覆可能沒有完成（沒有收到結束訊號）。請確認內容，必要時按「重新生成」。';

onUnmounted(() => {
  cancelAllQuickReplies();
  cancelAllImageGeneration();
  cancelComposerUpload();
  clearAllFlushTimers();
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
  void loadChatModes();
});
</script>

<template>
  <div
    :class="['chat-container', { 'sidebar-collapsed': sidebarCollapsed }]"
    :data-theme="theme"
  >
    <!-- 左側現代化對話清單側邊欄 (含漢堡選單：置頂 / 修改標籤 / 刪除，並支援雙主題) -->
    <ConversationSidebar
      :conversations="sidebarConversations"
      :active-conv-id="activeConvId"
      :streaming-conv-ids="streamingConvIds"
      @select="selectConversation"
      @create="startNewConversation"
      @rename="renameConversation"
      @toggle-pin="togglePinConversation"
      @delete="deleteConversation"
      @collapse-change="sidebarCollapsed = $event"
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
          <!-- D-055：對話模式（送出時帶入該模式的 System Prompt；在「對話模式」頁編輯） -->
          <label
            v-if="chatModes.length > 0"
            class="key-select mode-select"
            title="對話模式：送出時帶入該模式的 System Prompt（在「對話模式」頁編輯）"
          >
            <Sparkles :size="15" class="key-icon" />
            <span class="key-label">模式</span>
            <select
              data-testid="conv-mode-select"
              :value="activeModeId === null ? '' : String(activeModeId)"
              :disabled="isStreaming || modeSwitching"
              @change="onModeChange"
            >
              <option value="">不使用模式</option>
              <option v-for="m in chatModes" :key="m.id" :value="String(m.id)">{{ m.name }}</option>
            </select>
          </label>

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

          <MessageHistory
            v-model:edit-draft="editDraft"
            :messages="messages"
            :busy="isStreaming || isEstimating"
            :editing-id="editingMessageId"
            @start-edit="onStartEdit"
            @cancel-edit="onCancelEdit"
            @submit-edit="onSubmitEdit"
            @regenerate="onRegenerate"
            @use-as-context="onUseAsContext"
          />
          <!-- D-051：快捷欄固定放在最新回答的下方 -->
          <QuickActionBar
            v-if="showQuickActionBar"
            v-bind="quickActionBarProps"
            @toggle-rerun="toggleRerunMenu"
            @regenerate="onRegenerateLatest"
            @rerun-confirm="onRerunConfirm"
            @rerun-cancel="showRerunMenu = false"
            @pick="onQuickReplyPick"
          />
          <StreamingMessage
            v-if="isStreaming"
            :text="displayedText"
            :model-name="activeStream?.modelName || selectedModel"
            :pdf-progress="isPdfRunning ? pdfStreamingProgress : null"
            :reasoning="streamingReasoning"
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
            :disabled="isPdfOcrRunning"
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
          :ocr-api-key-id="ocrKeyContext.effectiveApiKeyId"
          :ocr-model="selectedModel"
          :ocr-base-url="ocrKeyContext.trimmedCustomBaseUrl"
          :ocr-key-alias="effectiveKeyObj?.alias || (customBaseUrl.trim() ? '自架 API' : '')"
          @ocr-updated="onPdfOcrUpdated"
          @ocr-running="onPdfOcrRunning"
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
                  · ⚠️ 疑似掃描檔（請先在 PDF 工作區執行 OCR）
                </template>
                <template v-else>
                  · 已就緒，輸入問題或留空直接送出即可生成
                  <template v-if="(composerAttachment.analysis?.ocr_done_pages ?? 0) > 0">
                    · 含 OCR 文字，可能有辨識錯誤
                  </template>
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

          <!-- D-046：附圖縮圖列（只有這次送出的圖片會傳給模型，舊訊息的圖片會換成文字） -->
          <div v-if="pendingImages.length > 0" class="composer-image-bar" data-testid="composer-image-bar">
            <div class="composer-image-list">
              <div
                v-for="img in pendingImages"
                :key="img.localId"
                :class="['composer-image-item', img.status]"
                :title="img.error || img.filename"
                data-testid="composer-image-item"
              >
                <img v-if="img.previewUrl" :src="img.previewUrl" :alt="img.filename" />
                <span v-else class="composer-image-name">{{ img.filename }}</span>
                <span v-if="img.status === 'uploading'" class="composer-image-state"><Loader2 :size="14" class="spin-icon" /></span>
                <span v-else-if="img.status === 'error'" class="composer-image-state error">失敗</span>
                <button
                  type="button"
                  class="composer-image-remove"
                  data-testid="composer-image-remove"
                  title="移除這張圖片"
                  @click="removeImage(img.localId)"
                >
                  <X :size="12" />
                </button>
              </div>
            </div>
            <div class="composer-image-note" data-testid="composer-vision-note">
              <template v-if="visionChecking">確認模型能否看圖中…</template>
              <template v-else-if="visionInfo && visionInfo.custom_endpoint">
                <label class="vision-toggle" data-testid="self-hosted-vision-toggle">
                  <input
                    type="checkbox"
                    :checked="visionInfo.supports_vision"
                    @change="onSelfHostedVisionToggle"
                  />
                  這個模型支援看圖（例如 LM Studio 載入了含 mmproj 檔案的模型）
                </label>
              </template>
              <template v-else-if="visionInfo && !visionInfo.supports_vision">
                <span class="vision-warning">目前模型「{{ selectedModel }}」不能看圖，請改選支援看圖的模型，或移除圖片。</span>
              </template>
              <template v-else-if="visionError">
                <span class="vision-warning">{{ visionError }}</span>
              </template>
              <template v-else>
                最多 {{ MAX_IMAGES_PER_MESSAGE }} 張。只有這次的圖片會送給模型，之後的提問只會看到圖片檔名。
              </template>
            </div>
          </div>

          <!-- D-050：網頁搜尋說明（Tavily） -->
          <WebSearchPanel
            v-if="webSearchOn && !imageGenMode"
            :key-id="effectiveSearchKeyId"
            @update:key-id="(v) => (webSearchKeyId = v)"
            :rewrite="webSearchRewrite"
            @update:rewrite="(v) => (webSearchRewrite = v)"
            :status="webSearchStatus"
            :disabled="isStreaming"
          />
          <div v-if="isWebSearching" class="web-search-running" data-testid="web-search-running">
            <Loader2 :size="13" class="spin-icon" /> {{ webSearchRewrite ? '正在整理搜尋關鍵字並搜尋網頁…' : '正在搜尋網頁…' }}
          </div>

          <!-- D-049：生圖設定（只接自架 OpenAI 相容生圖伺服器） -->
          <ImageGenPanel
            v-if="imageGenMode"
            v-model="imageGenSettings"
            :running="isImageGenRunning"
            :disabled="isStreaming"
          />

          <textarea
            ref="textareaEl"
            v-model="inputText"
            :placeholder="imageGenMode ? '描述想生成的圖片，例如「夕陽下的海邊小鎮，水彩風格」…' : composerAttachment ? '輸入針對這份 PDF 的指令（留空直接按發送＝自動產生摘要）…' : '輸入訊息，可貼上截圖，或拖曳 PDF／圖片到此處…'"
            rows="1"
            @keydown.enter.exact.prevent="sendMessage"
            @paste="onComposerPaste"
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
              <button
                type="button"
                class="pdf-toggle-btn"
                data-testid="attach-image-btn"
                :disabled="isStreaming || pendingImages.length >= MAX_IMAGES_PER_MESSAGE"
                title="附加圖片（png／jpg／webp，也可以直接貼上或拖放）"
                @click="triggerImagePicker"
              >
                <ImagePlus :size="15" />
                <span>圖片</span>
              </button>
              <input
                ref="imageFileInputEl"
                type="file"
                class="hidden-file-input"
                data-testid="image-file-input"
                :accept="IMAGE_ACCEPT"
                multiple
                @change="onImageInputChange"
              />
              <button
                type="button"
                :class="['pdf-toggle-btn', { active: imageGenMode }]"
                data-testid="image-gen-toggle"
                :aria-pressed="imageGenMode"
                :disabled="isStreaming || isImageGenRunning"
                :title="imageGenMode ? '目前是生圖：輸入框的文字會拿去生成圖片。按一下回到一般對話' : '用自架生圖伺服器生成圖片'"
                @click="toggleImageGenMode"
              >
                <Palette :size="15" />
                <span>{{ imageGenMode ? '生圖：開' : '生圖' }}</span>
              </button>
              <button
                type="button"
                :class="['pdf-toggle-btn', { active: webSearchOn }]"
                data-testid="web-search-toggle"
                :aria-pressed="webSearchOn"
                :disabled="isStreaming || isImageGenRunning || !!composerAttachment"
                :title="webSearchOn ? '這則訊息會先用 Tavily 搜尋網頁，回答附來源（用掉一次搜尋額度）。按一下關閉' : '這則訊息先搜尋網頁再回答（Tavily）'"
                @click="toggleWebSearch"
              >
                <Globe :size="15" />
                <span>{{ webSearchOn ? '搜尋：開' : '搜尋：關' }}</span>
              </button>
              <button
                v-if="showThinkingToggle"
                type="button"
                :class="['pdf-toggle-btn', { active: thinkingShownOn }]"
                data-testid="thinking-toggle"
                :aria-pressed="thinkingShownOn"
                :disabled="isStreaming || thinkingLocked"
                :title="thinkingToggleTitle"
                @click="toggleThinking"
              >
                <Brain :size="15" />
                <span>{{ thinkingLocked ? '思考：固定開' : thinkingOn ? '思考：開' : '思考：關' }}</span>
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
              v-else-if="isImageGenRunning"
              type="button"
              class="stop-btn"
              data-testid="image-gen-stop-btn"
              @click="stopImageGeneration"
            >
              <Square :size="13" fill="currentColor" />
              停止生圖
            </button>
            <button
              v-else
              type="button"
              class="send-btn"
              :disabled="imageGenMode ? (!inputText.trim() || !imageGenReady) : webSearchOn ? (isUploadingImages || !inputText.trim() || (webSearchStatus !== null && !webSearchReady)) : (isEstimating || isUploadingImages || (!inputText.trim() && readyImages.length === 0 && !(composerAttachment && !composerAttachment.analysis?.is_scanned_suspected)))"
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
.web-search-running {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px 0;
  font-size: 0.75rem;
  color: var(--t-text-subtle);
}

.chat-container {
  display: flex;
  height: calc(100vh - 64px);
  background-color: var(--t-bg);
  color: var(--t-text);
  position: relative;
  transition: background-color 0.25s ease;
}

/* ───────── 側欄收合後：聊天區多出的寬度給輸入框、快捷欄與空狀態 ───────── */
.chat-container.sidebar-collapsed .input-wrapper {
  max-width: 1160px;
}

.chat-container.sidebar-collapsed .empty-state {
  max-width: 980px;
}

/* ───────── D-046：輸入框附圖 ───────── */
.hidden-file-input {
  display: none;
}

.composer-image-bar {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px 10px 0;
}

.composer-image-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.composer-image-item {
  position: relative;
  width: 64px;
  height: 64px;
  border-radius: 10px;
  overflow: hidden;
  border: 1px solid var(--t-border);
  background: var(--t-chip-bg);
  display: flex;
  align-items: center;
  justify-content: center;
}

.composer-image-item.error {
  border-color: #dc2626;
}

.composer-image-item img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.composer-image-name {
  font-size: 0.65rem;
  padding: 2px;
  word-break: break-all;
  color: var(--t-text-subtle);
}

.composer-image-state {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(0, 0, 0, 0.35);
  color: #ffffff;
  font-size: 0.7rem;
}

.composer-image-state.error {
  background: rgba(220, 38, 38, 0.6);
}

.composer-image-remove {
  position: absolute;
  top: 2px;
  right: 2px;
  width: 18px;
  height: 18px;
  border: none;
  border-radius: 50%;
  background: rgba(0, 0, 0, 0.55);
  color: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  padding: 0;
}

.composer-image-note {
  font-size: 0.75rem;
  color: var(--t-text-subtle);
}

.vision-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}

.vision-warning {
  color: #b45309;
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
