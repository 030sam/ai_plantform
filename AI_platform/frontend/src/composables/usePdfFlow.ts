import { ref, computed, nextTick, type Ref } from 'vue';
import type { ChatMessage } from '../components/MessageHistory.vue';
import { fetchPdfRunSSE, type SSEMetaData, type SSEUsageData } from '../api/sse';
import {
  estimateAttachment,
  fetchPdfActions,
  parseApiErrorResponse,
  AttachmentApiError,
  type AttachmentItem,
  type PdfActionItem,
  type EstimateResponse,
  type StructuredErrorPayload,
} from '../api/attachments';
import type { useStreamSessions } from './useStreamSessions';
import type { useConversations } from './useConversations';
import { STREAM_INTERRUPTED_MESSAGE } from '../utils/streamInterrupted';

/**
 * PDF 工作區與 PDF 功能的執行流程（D-063，自 ChatView.vue 抽出；行為不變）。
 * 包含：PDF 面板狀態、附件清單與目前檔案、OCR 完成後的處理、快速功能的預估（含長文件問答檢索錯誤）、
 * 預估確認後的 /pdf-run 串流（Map-Reduce 進度、錯誤、停止與中斷），以及輸入框夾帶 PDF 直接送出。
 * 程式碼原樣搬移；原本直接讀寫 ChatView 變數的地方改經由 deps。
 */
export interface PdfFlowDeps {
  activeConvId: Ref<number | null>;
  selectedModel: Ref<string>;
  /** 目前選的金鑰別名（錯誤卡顯示用；沒有時回傳 null） */
  getSelectedKeyAlias: () => string | null;
  /** 實際送出的金鑰 id 與自架網址（ChatView.getRequestKeyContext，P-15 規則） */
  getRequestKeyContext: () => { trimmedCustomBaseUrl: string; effectiveApiKeyId: number | null };
  /** 輸入框夾帶的 PDF（usePdfComposerUpload 在這之後建立，所以用函式存取） */
  getComposerAttachment: () => AttachmentItem | null;
  setComposerAttachment: (att: AttachmentItem | null) => void;
  cancelComposerUpload: () => void;
  /** 焦點移回輸入框 */
  focusComposer: () => void;
  /** 清空輸入框文字 */
  clearComposerInput: () => void;
  /** 清掉全域錯誤橫幅 */
  clearGlobalError: () => void;
  setConvError: (convId: number, msg: string) => void;
  setConvWarning: (convId: number, msg: string) => void;
  scrollToBottom: () => void;
  /** 停止或中斷後，等後端把回覆寫成 aborted（D-055） */
  reloadUntilSettled: (convId: number) => Promise<void>;
  streams: Pick<
    ReturnType<typeof useStreamSessions>,
    | 'streamSessions'
    | 'isStreaming'
    | 'startStreamSession'
    | 'appendChunkToSession'
    | 'appendReasoningToSession'
    | 'finishStreamSession'
    | 'releaseStreamSession'
  >;
  conversations: Pick<
    ReturnType<typeof useConversations>,
    | 'messagesByConv'
    | 'appendConvMessage'
    | 'createNewConversation'
    | 'revealConversation'
    | 'loadConversations'
    | 'reloadConversationMessages'
  >;
}

export function usePdfFlow(deps: PdfFlowDeps) {
  const { activeConvId, selectedModel, getRequestKeyContext, setConvError, setConvWarning, scrollToBottom, reloadUntilSettled } = deps;
  const {
    streamSessions,
    isStreaming,
    startStreamSession,
    appendChunkToSession,
    appendReasoningToSession,
    finishStreamSession,
    releaseStreamSession,
  } = deps.streams;
  const {
    messagesByConv,
    appendConvMessage,
    createNewConversation,
    revealConversation,
    loadConversations,
    reloadConversationMessages,
  } = deps.conversations;
  // 輸入框夾帶的 PDF：保留原本 composerAttachment.value 的寫法，實際讀寫 usePdfComposerUpload 的狀態
  const composerAttachment = {
    get value(): AttachmentItem | null {
      return deps.getComposerAttachment();
    },
    set value(att: AttachmentItem | null) {
      deps.setComposerAttachment(att);
    },
  };
  const cancelComposerUpload = () => deps.cancelComposerUpload();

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
      deps.focusComposer();
    });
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
          api_key_alias: deps.getSelectedKeyAlias(),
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
      api_key_alias: raw?.api_key_alias ?? deps.getSelectedKeyAlias(),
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
    deps.clearGlobalError();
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

      deps.clearComposerInput();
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
  return {
    showPdfPanel,
    pdfAttachments,
    selectedAttachment,
    selectedAction,
    selectedActionParams,
    lastEstimatedParams,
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
  };
}
