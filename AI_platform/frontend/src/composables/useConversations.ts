import { ref, computed, watch, type Ref } from 'vue';
import type { ChatMessage } from '../components/MessageHistory.vue';
import type { SidebarConversationItem } from '../components/ConversationSidebar.vue';
import type { ConvStreamSession } from './useStreamSessions';
import { RESTORE_CONV_KEY, restoredValue, writeRestoreValue } from '../utils/pageRestore';

/** D-055：對話另外帶著它使用的對話模式（null：不使用模式） */
type ConversationItem = SidebarConversationItem & { mode_id?: number | null };

/**
 * 對話清單與每個對話的訊息（P-12 第 3 次，自 ChatView.vue 抽出；行為不變）。
 * 負責載入清單、新增、改名、置頂、刪除、切換，以及從後端重新載入某個對話的訊息。
 * activeConvId 由 ChatView 建立並傳入，因為串流 session 與橫幅 composable 也依賴它。
 */
export interface ConversationsDeps {
  activeConvId: Ref<number | null>;
  /** 取得某對話目前的串流 session（重新載入訊息時保留串流中的佔位與使用者訊息） */
  getStreamSession: (convId: number) => ConvStreamSession | undefined;
  /** 清掉全域錯誤橫幅 */
  clearGlobalError: () => void;
  /** 切換到別的對話或新增對話時，關閉 PDF 面板並清空 PDF 流程狀態 */
  resetConversationUi: () => void;
  /** 對話刪除後清掉它的串流 session 與橫幅 */
  onConversationDeleted: (convId: number) => void;
  /** 訊息重新載入完成且為目前對話時呼叫（捲到最底） */
  onActiveMessagesLoaded: () => void;
  /** D-055：新增對話時要套用的對話模式（沒有就不帶） */
  getNewConversationModeId?: () => number | null;
}

export function useConversations(deps: ConversationsDeps) {
  const { activeConvId } = deps;
  const conversations = ref<ConversationItem[]>([]);
  const activeConvTitle = ref('新對話');
  const messagesByConv = ref<Record<number, ChatMessage[]>>({});
  const fetchSeqByConv: Record<number, number> = {};

  // 重新整理還原（PO 2026-12-05）：重新整理時回到上次開著的對話（只在這次頁面載入後第一次載入清單時用一次）
  let pendingRestoreId: number | null = (() => {
    const n = Number(restoredValue(RESTORE_CONV_KEY));
    return Number.isInteger(n) && n > 0 ? n : null;
  })();
  watch(activeConvId, (id) => writeRestoreValue(RESTORE_CONV_KEY, id !== null ? String(id) : null));

  const messages = computed(() =>
    activeConvId.value !== null ? (messagesByConv.value[activeConvId.value] ?? []) : []
  );

  function appendConvMessage(convId: number, msg: ChatMessage) {
    const prev = messagesByConv.value[convId] ?? [];
    messagesByConv.value = {
      ...messagesByConv.value,
      [convId]: [...prev, msg],
    };
  }

  async function loadConversations() {
    try {
      const res = await fetch('/api/conversations');
      if (res.ok) {
        conversations.value = await res.json();
        if (conversations.value.length > 0 && !activeConvId.value) {
          const restoreId = pendingRestoreId;
          pendingRestoreId = null;
          const target = restoreId !== null && conversations.value.some(c => c.id === restoreId)
            ? restoreId
            : conversations.value[0].id;
          selectConversation(target);
        }
      }
    } catch (err) {
      console.error('載入對話清單失敗:', err);
    }
  }

  async function reloadConversationMessages(targetId: number) {
    const mySeq = (fetchSeqByConv[targetId] = (fetchSeqByConv[targetId] || 0) + 1);
    try {
      const res = await fetch(`/api/conversations/${targetId}/messages`);
      if (!res.ok) return;
      const fetched: ChatMessage[] = await res.json();
      if (mySeq !== fetchSeqByConv[targetId]) return;

      const sess = deps.getStreamSession(targetId);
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
        deps.onActiveMessagesLoaded();
      }
    } catch (err) {
      console.error('載入訊息失敗:', err);
    }
  }

  async function createNewConversation() {
    try {
      const modeId = deps.getNewConversationModeId?.() ?? null;
      const res = await fetch('/api/conversations', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: '新對話', ...(modeId !== null ? { mode_id: modeId } : {}) }),
      });
      if (res.ok) {
        const newConv: ConversationItem = await res.json();
        messagesByConv.value = { ...messagesByConv.value, [newConv.id]: [] };
        activeConvId.value = newConv.id;
        activeConvTitle.value = newConv.title || '新對話';
        deps.clearGlobalError();
        deps.resetConversationUi();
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

  /**
   * D-055（掃描 H2）：設定對話使用的模式（null：不使用模式）。之後送出時後端會帶入該模式的 System Prompt。
   * 成功回傳空字串；失敗回傳要顯示的錯誤訊息。
   */
  async function setConversationMode(id: number, modeId: number | null): Promise<string> {
    try {
      const res = await fetch(`/api/conversations/${id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode_id: modeId }),
      });
      if (!res.ok) {
        let detail = '';
        try {
          const body = await res.json();
          detail = typeof body?.detail === 'string' ? body.detail : '';
        } catch {
          // ignore
        }
        return `切換對話模式失敗${detail ? `：${detail}` : `（HTTP ${res.status}）`}`;
      }
      const updated: ConversationItem = await res.json();
      conversations.value = conversations.value.map((c) =>
        c.id === id ? { ...c, mode_id: updated.mode_id ?? null } : c
      );
      return '';
    } catch (err) {
      console.error('切換對話模式失敗:', err);
      return '切換對話模式失敗：連不到後端';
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
        deps.onConversationDeleted(id);
        const { [id]: _m, ...restMsgs } = messagesByConv.value;
        messagesByConv.value = restMsgs;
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
    deps.clearGlobalError();
    const found = conversations.value.find(c => c.id === id);
    if (found) {
      activeConvTitle.value = found.title;
    } else if (isSwitching) {
      activeConvTitle.value = '對話';
    }
    if (isSwitching) {
      deps.resetConversationUi();
    }
    await reloadConversationMessages(id);
  }

  return {
    conversations,
    activeConvTitle,
    messagesByConv,
    messages,
    appendConvMessage,
    loadConversations,
    reloadConversationMessages,
    createNewConversation,
    renameConversation,
    togglePinConversation,
    setConversationMode,
    deleteConversation,
    selectConversation,
  };
}
