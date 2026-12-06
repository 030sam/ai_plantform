import { ref, type Ref } from 'vue';
import type { ChatMessage } from '../components/MessageHistory.vue';
import { AttachmentApiError } from '../api/attachments';
import { requestQuickReplies, type QuickReplyItem, type QuickReplyTarget } from '../api/quickReplies';

/**
 * 情境式快捷欄（第三階段第二批模組 G，P3-38，D-045 第 5 點 / D-047）
 * - 一般對話回覆完成後，另外請模型建議 2 ~ 4 個下一步按鈕，結果存在該則回覆的 metadata.quick_replies。
 * - D-051：拿掉「建議：開／關」按鈕，一律產生（舊的 localStorage 關閉設定不再讀取）。
 * - 送出新訊息、刪除對話或離開頁面時，中止還在進行的建議請求（後端會取消上游呼叫）。
 */
export interface QuickRepliesDeps {
  messagesByConv: Ref<Record<number, ChatMessage[]>>;
}

export function quickReplyItemsOf(msg: ChatMessage | null | undefined): QuickReplyItem[] {
  const items = msg?.metadata?.quick_replies?.items;
  if (!Array.isArray(items)) return [];
  return items.filter(
    (it: any): it is QuickReplyItem => !!it && typeof it.label === 'string' && typeof it.prompt === 'string'
  );
}

export function useQuickReplies(deps: QuickRepliesDeps) {
  const quickReplyLoading = ref<Record<number, number | null>>({});
  const quickReplyErrors = ref<Record<number, string>>({});
  const controllers: Record<number, AbortController> = {};

  function setConvState<T>(store: Ref<Record<number, T>>, convId: number, value: T) {
    store.value = { ...store.value, [convId]: value };
  }

  function saveItems(convId: number, messageId: number, items: QuickReplyItem[], model?: string | null) {
    const list = deps.messagesByConv.value[convId];
    if (!list) return;
    deps.messagesByConv.value = {
      ...deps.messagesByConv.value,
      [convId]: list.map((m) =>
        m.id === messageId ? { ...m, metadata: { ...(m.metadata || {}), quick_replies: { items, model: model ?? null } } } : m
      ),
    };
  }

  function cancelQuickReplies(convId: number) {
    controllers[convId]?.abort();
    delete controllers[convId];
    setConvState(quickReplyLoading, convId, null);
  }

  function cancelAllQuickReplies() {
    Object.keys(controllers).forEach((id) => cancelQuickReplies(Number(id)));
  }

  /** 回覆完成後呼叫；已經有建議時不會呼叫模型 */
  async function requestQuickRepliesFor(convId: number, messageId: number, target: QuickReplyTarget): Promise<void> {
    if (!target.model) return;
    const msg = deps.messagesByConv.value[convId]?.find((m) => m.id === messageId);
    if (msg && msg.metadata?.quick_replies) return;

    cancelQuickReplies(convId);
    const controller = new AbortController();
    controllers[convId] = controller;
    setConvState(quickReplyLoading, convId, messageId);
    setConvState(quickReplyErrors, convId, '');
    try {
      const result = await requestQuickReplies(convId, messageId, target, controller.signal);
      if (controller.signal.aborted) return;
      saveItems(convId, messageId, result.items, result.model);
    } catch (err: any) {
      if (controller.signal.aborted || err?.name === 'AbortError') return;
      const msgText = err instanceof AttachmentApiError ? err.friendlyMessage : err?.message || '連線錯誤';
      setConvState(quickReplyErrors, convId, msgText);
    } finally {
      if (controllers[convId] === controller) {
        delete controllers[convId];
        setConvState(quickReplyLoading, convId, null);
      }
    }
  }

  function clearQuickReplyError(convId: number) {
    setConvState(quickReplyErrors, convId, '');
  }

  return {
    quickReplyLoading,
    quickReplyErrors,
    requestQuickRepliesFor,
    cancelQuickReplies,
    cancelAllQuickReplies,
    clearQuickReplyError,
  };
}
