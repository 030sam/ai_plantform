import { ref, watch, type Ref, type ComputedRef } from 'vue';
import type { ChatMessage } from '../components/MessageHistory.vue';
import { fetchSSE } from '../api/sse';
import { latestAnswerGroup, type AnswerGroup } from '../utils/answerGroups';
import { resolveRunTarget, resolveRegenerateTarget, type RunTarget, type RunKeyItem } from '../utils/runTarget';
import { STREAM_INTERRUPTED_MESSAGE } from '../utils/streamInterrupted';
import type { useStreamSessions } from './useStreamSessions';
import type { useConversations } from './useConversations';
import type { useQuickReplies } from './useQuickReplies';
import type { PendingTierConfirm } from './useTierConfirm';

/**
 * D-048：換模型再跑、重新生成、編輯訊息、後續用這份（D-063，自 ChatView.vue 抽出；行為不變）。
 * 快捷欄要顯示哪些按鈕（canRerunLatest 等）仍在 ChatView 計算，這裡只負責選單／編輯狀態與送出。
 */
export interface AnswerActionsDeps {
  activeConvId: Ref<number | null>;
  selectedModel: Ref<string>;
  selectedKeyId: Ref<number | null>;
  customBaseUrl: Ref<string>;
  getKeys: () => RunKeyItem[];
  /** 目前對話最新一輪的回答組 */
  latestGroup: ComputedRef<AnswerGroup | null>;
  isEstimating: Ref<boolean>;
  getRequestKeyContext: () => { trimmedCustomBaseUrl: string; effectiveApiKeyId: number | null };
  thinkingOption: () => { thinking: true } | Record<string, never>;
  setConvError: (convId: number, msg: string) => void;
  setConvWarning: (convId: number, msg: string) => void;
  clearGlobalError: () => void;
  scrollToBottom: () => void;
  reloadUntilSettled: (convId: number) => Promise<void>;
  clearTierConfirm: (convId: number | null) => void;
  setTierConfirm: (convId: number, pending: PendingTierConfirm) => void;
  quickReplies: Pick<
    ReturnType<typeof useQuickReplies>,
    'requestQuickRepliesFor' | 'cancelQuickReplies' | 'clearQuickReplyError'
  >;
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
    'messagesByConv' | 'loadConversations' | 'reloadConversationMessages'
  >;
}

export function useAnswerActions(deps: AnswerActionsDeps) {
  const {
    activeConvId,
    selectedModel,
    selectedKeyId,
    customBaseUrl,
    latestGroup,
    isEstimating,
    getRequestKeyContext,
    thinkingOption,
    setConvError,
    setConvWarning,
    scrollToBottom,
    reloadUntilSettled,
    clearTierConfirm,
  } = deps;
  const { requestQuickRepliesFor, cancelQuickReplies, clearQuickReplyError } = deps.quickReplies;
  const {
    streamSessions,
    isStreaming,
    startStreamSession,
    appendChunkToSession,
    appendReasoningToSession,
    finishStreamSession,
    releaseStreamSession,
  } = deps.streams;
  const { messagesByConv, loadConversations, reloadConversationMessages } = deps.conversations;

  const showRerunMenu = ref(false);
  const rerunMenuError = ref('');
  const editingMessageId = ref<number | null>(null);
  const editDraft = ref('');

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
    const res = resolveRunTarget(model, baseUrl, deps.getKeys(), selectedKeyId.value);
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
    const res = resolveRegenerateTarget(msg, deps.getKeys(), selectedKeyId.value, customBaseUrl.value);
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
    deps.clearGlobalError();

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
        deps.setTierConfirm(targetConvId, {
          text: '',
          model,
          keyId: apiKeyId,
          detail: (err.errorDetail?.details as Record<string, any>) ?? null,
          message: err.errorDetail?.message || err.message || '本次輸入超過長上下文門檻，將改用階梯價',
          retry: () => void runAnswerAction(action, true),
        });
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
  return {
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
  };
}
