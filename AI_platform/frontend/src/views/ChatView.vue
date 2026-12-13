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
import ModelSelectorWidget from '../components/ModelSelectorWidget.vue';
import ConversationSidebar from '../components/ConversationSidebar.vue';
import PdfUploadZone from '../components/pdf/PdfUploadZone.vue';
import PdfQuickActions from '../components/pdf/PdfQuickActions.vue';
import PdfEstimateCard from '../components/pdf/PdfEstimateCard.vue';
import { fetchSSE } from '../api/sse';
import { IMAGE_ACCEPT, MAX_IMAGES_PER_MESSAGE } from '../api/attachments';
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
import { usePdfFlow } from '../composables/usePdfFlow';
import { useAnswerActions } from '../composables/useAnswerActions';
import { useTierConfirm } from '../composables/useTierConfirm';
import { cloudProviderOf } from '../utils/runTarget';
import { STREAM_INTERRUPTED_MESSAGE } from '../utils/streamInterrupted';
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
const streams = useStreamSessions(activeConvId);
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
} = streams;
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
const convs = useConversations({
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
} = convs;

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
const {
  thinkingOn,
  toggleThinking,
  thinkingSupport,
  thinkingSupported,
  thinkingLocked,
  thinkingForced,
  refreshThinkingSupport,
} = useThinking();
const showThinkingToggle = computed(() => thinkingSupported.value && !imageGenMode.value);
/** 按鈕顯示的狀態：固定會思考的模型一律算「開」 */
const thinkingShownOn = computed(() => thinkingLocked.value || thinkingOn.value);
const thinkingToggleLabel = computed(() => {
  if (thinkingForced.value) return '思考：強制開';
  if (thinkingLocked.value) return '思考：固定開';
  return thinkingOn.value ? '思考：開' : '思考：關';
});
const thinkingToggleTitle = computed(() => {
  if (thinkingForced.value) return '已在「模式設定 > 思考模式設定」強制開啟思考；要關閉請到該設定取消勾選';
  if (thinkingLocked.value) return '這個模型一定會先思考（無法關閉）；思考過程有回傳時會顯示，開始回答後自動收起';
  if (thinkingOn.value) {
    return '模型會先思考再回答（較慢，思考也算輸出 Token）；思考過程有回傳時會顯示，開始回答後自動收起。按一下關閉';
  }
  // D-072：依模型說明「關」的實際效果
  const effect = thinkingSupport.value?.off_effect;
  if (effect === 'minimum') return '這個模型不能完全不思考，「關」會降到最低思考量、不顯示思考過程。按一下開啟';
  if (effect === 'default') return '不另外要求模型思考（模型仍可能在內部思考，但不顯示）。按一下開啟';
  return '模型不先思考，直接回答。按一下開啟';
});

// D-072：自架模型查不到思考能力時，一次性提示可以到「模式設定 > 思考模式設定」強制開啟（每個模型只提示一次）
const THINKING_HINT_SEEN_KEY = 'ai_platform_thinking_hint_seen';
const THINKING_SETTINGS_PREFILL_KEY = 'ai_platform_thinking_settings_prefill';
const thinkingHintModel = ref('');
function readThinkingHintSeen(): string[] {
  try {
    const raw = JSON.parse(localStorage.getItem(THINKING_HINT_SEEN_KEY) || '[]');
    return Array.isArray(raw) ? raw.filter((x): x is string => typeof x === 'string') : [];
  } catch {
    return [];
  }
}
function markThinkingHintSeen(model: string) {
  const seen = readThinkingHintSeen().filter(m => m !== model);
  seen.push(model);
  try {
    localStorage.setItem(THINKING_HINT_SEEN_KEY, JSON.stringify(seen.slice(-200)));
  } catch {
    // ignore
  }
}
watch(thinkingSupport, info => {
  const model = info?.model?.trim() || '';
  if (!info || !model || model !== selectedModel.value.trim()) {
    thinkingHintModel.value = '';
    return;
  }
  if (info.custom_endpoint && !info.supports_thinking && !readThinkingHintSeen().includes(model)) {
    thinkingHintModel.value = model;
    markThinkingHintSeen(model); // 出現過就算提示過，不會每次換回來都再跳
  } else if (thinkingHintModel.value !== model) {
    thinkingHintModel.value = '';
  }
});
function dismissThinkingHint() {
  thinkingHintModel.value = '';
}
function openThinkingSettings() {
  try {
    sessionStorage.setItem(THINKING_SETTINGS_PREFILL_KEY, thinkingHintModel.value);
  } catch {
    // ignore
  }
  thinkingHintModel.value = '';
  emit('navigate-tab', 'modes');
}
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
const { theme } = useTheme();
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

// D-034：一般聊天超過長上下文門檻時，需使用者按「同意並送出」才會以階梯價執行（D-063：抽到 useTierConfirm，行為不變）
const {
  activeTierConfirm,
  clearTierConfirm,
  setTierConfirm,
  takeConfirmTieredForNextSend,
  formatTierUsd,
  agreeTierConfirm,
  cancelTierConfirm,
} = useTierConfirm({
  activeConvId,
  isStreaming: () => isStreaming.value,
  inputText,
  selectedModel,
  selectedKeyId,
  sendMessage: () => sendMessage(),
});
const messagesContainer = ref<HTMLElement | null>(null);

// ---- 第二階段 PDF 分析與快速功能（D-063：狀態、預估與 /pdf-run 流程已抽到 usePdfFlow，行為不變） ----
const {
  showPdfPanel,
  selectedAttachment,
  selectedAction,
  selectedActionParams,
  currentEstimate,
  isEstimating,
  estimateStale,
  estimateError,
  quickActionsError,
  estimatesByAction,
  lastEstimateDocTokens,
  isLongDocForQa,
  isPdfOcrRunning,
  ocrKeyContext,
  resetPdfFlowState,
  onComposerPdfUploaded,
  togglePdfPanel,
  onPdfAttachmentsUpdated,
  onPdfUploaded,
  onPdfSelected,
  onPdfOcrRunning,
  onPdfOcrUpdated,
  onPdfDeleted,
  onPdfComponentError,
  onSelectPdfAction,
  onPdfActionParamsChange,
  onCancelEstimate,
  recalculateEstimate,
  onConfirmPdfRun,
  sendWithComposerAttachment,
} = usePdfFlow({
  activeConvId,
  selectedModel,
  getSelectedKeyAlias: () => selectedKeyObj.value?.alias ?? null,
  getRequestKeyContext,
  getComposerAttachment: () => composerAttachment.value,
  setComposerAttachment: (att) => {
    composerAttachment.value = att;
  },
  cancelComposerUpload: () => cancelComposerUpload(),
  focusComposer: () => {
    textareaEl.value?.focus();
  },
  clearComposerInput: () => {
    inputText.value = '';
  },
  clearGlobalError: () => {
    globalErrorBanner.value = '';
  },
  setConvError,
  setConvWarning,
  scrollToBottom,
  reloadUntilSettled,
  streams,
  conversations: convs,
});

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

const CLOUD_KEY_PROVIDERS = ['gemini', 'anthropic'];
const PROVIDER_LABEL: Record<string, string> = { gemini: 'Gemini', anthropic: 'Anthropic' };

/**
 * D-075：送出前確認金鑰和模型是同一家供應商。
 * 原本選了沒有對應金鑰的模型時會沿用原本的金鑰（例如用 Gemini 金鑰送 Claude 模型）：
 * live 模式上游回 401 並把失敗記在錯的金鑰上；mock 模式則把用量全記在那把金鑰底下，儀表板金鑰和模型對不上。
 * 有同供應商的金鑰就自動換過去；沒有就回傳錯誤訊息（不送出）。自架端點、自架金鑰、綁了網址的金鑰不檢查。
 */
function ensureKeyMatchesModel(): string | null {
  if (customBaseUrl.value.trim()) return null;
  const keyObj = selectedKeyObj.value;
  if (!keyObj) return null;
  const keyProvider = keyObj.provider.toLowerCase();
  if (!CLOUD_KEY_PROVIDERS.includes(keyProvider) || (keyObj.base_url || '').trim()) return null;
  const modelProvider = cloudProviderOf(selectedModel.value);
  if (modelProvider === keyProvider) return null;
  const match = keys.value.find(
    (k) => k.provider.toLowerCase() === modelProvider && !(k.base_url || '').trim()
  );
  if (match) {
    selectedKeyId.value = match.id;
    return null;
  }
  return `目前選的金鑰「${keyObj.alias}」是 ${PROVIDER_LABEL[keyProvider]} 的，不能用「${selectedModel.value}」。請先到「金鑰管理」新增 ${PROVIDER_LABEL[modelProvider]} 金鑰，或改選其他模型。`;
}

async function sendMessage() {
  if (imageGenMode.value) {
    await sendImageGeneration();
    return;
  }
  const text = inputText.value.trim();
  if (isStreaming.value || isEstimating.value) return;
  // D-075：金鑰與模型供應商不符時先換成對的金鑰，換不了就擋下（PDF 附件流程也一樣）
  const keyModelError = ensureKeyMatchesModel();
  if (keyModelError) {
    if (activeConvId.value) setConvError(activeConvId.value, keyModelError);
    else globalErrorBanner.value = keyModelError;
    return;
  }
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
  const confirmTiered = takeConfirmTieredForNextSend();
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
      setTierConfirm(targetConvId, {
        text,
        model: sendModel,
        keyId: selectedKeyId.value,
        detail: (err.errorDetail?.details as Record<string, any>) ?? null,
        message: err.errorDetail?.message || err.message || '本次輸入超過長上下文門檻，將改用階梯價',
      });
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
const {
  showRerunMenu,
  rerunMenuError,
  editingMessageId,
  editDraft,
  toggleRerunMenu,
  onRerunConfirm,
  onRegenerate,
  onStartEdit,
  onCancelEdit,
  onSubmitEdit,
  onUseAsContext,
} = useAnswerActions({
  activeConvId,
  selectedModel,
  selectedKeyId,
  customBaseUrl,
  getKeys: () => keys.value,
  latestGroup,
  isEstimating,
  getRequestKeyContext,
  thinkingOption,
  setConvError,
  setConvWarning,
  clearGlobalError: () => {
    globalErrorBanner.value = '';
  },
  scrollToBottom,
  reloadUntilSettled,
  clearTierConfirm,
  setTierConfirm,
  quickReplies: { requestQuickRepliesFor, cancelQuickReplies, clearQuickReplyError },
  streams,
  conversations: convs,
});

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

      <!-- D-072：自架模型查不到思考能力的一次性提示 -->
      <div v-if="thinkingHintModel" class="warning-banner thinking-hint-banner" role="status" data-testid="thinking-hint">
        <CircleAlert :size="16" />
        <span>自架模型「{{ thinkingHintModel }}」可能沒有思考模式（伺服器沒有回報）。如果確定它會思考，可以到「模式設定 &gt; 思考模式設定」強制開啟。</span>
        <button type="button" class="banner-action-btn" data-testid="thinking-hint-goto" @click="openThinkingSettings">
          前往設定 →
        </button>
        <button class="banner-close" type="button" title="知道了" @click="dismissThinkingHint">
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
                <span>{{ thinkingToggleLabel }}</span>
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

<!-- D-063：樣式搬到 ChatView.css（仍是 scoped，內容未改） -->
<style scoped src="./ChatView.css"></style>

