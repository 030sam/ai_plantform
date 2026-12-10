import { ref, computed, watch, type Ref } from 'vue';
import type { ChatMessage } from '../components/MessageHistory.vue';
import type { SidebarConversationItem } from '../components/ConversationSidebar.vue';
import type { ConvStreamSession } from './useStreamSessions';
import { RESTORE_CONV_KEY, restoredValue, writeRestoreValue } from '../utils/pageRestore';

/** D-055：對話另外帶著它使用的對話模式（null：不使用模式） */
type ConversationItem = SidebarConversationItem & { mode_id?: number | null };

/** 後端建立對話時的預設標題；送出第一則訊息時後端會依內容改名（chat／pdf-run／生圖） */
const DEFAULT_TITLE = '新對話';

/**
 * 對話清單與每個對話的訊息（P-12 第 3 次，自 ChatView.vue 抽出；行為不變）。
 * 負責載入清單、新增、改名、置頂、刪除、切換，以及從後端重新載入某個對話的訊息。
 * activeConvId 由 ChatView 建立並傳入，因為串流 session 與橫幅 composable 也依賴它。
 *
 * D-057（PO 2026-12-07）：按「新增對話」只回到空白畫面，不建立對話、不出現在左側清單。
 * 送出第一則訊息（或附圖、上傳 PDF 需要對話 id）時才建立；建立後先隱藏，
 * 第一則訊息送出（後端已依內容命名）後才顯示在清單，標題用系統產生的標題。
 * D-063：附圖／PDF 後沒送出就重新整理，後端清單本身就不列出這種沒有訊息的「新對話」。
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
  const activeConvTitle = ref(DEFAULT_TITLE);
  // D-057：已建立但還沒送出第一則訊息的對話（不顯示在左側清單）
  const hiddenConvIds = ref<Set<number>>(new Set());
  /** 左側清單要顯示的對話（去掉還沒送出第一則訊息的對話） */
  const sidebarConversations = computed(() =>
    hiddenConvIds.value.size === 0
      ? conversations.value
      : conversations.value.filter((c) => !hiddenConvIds.value.has(c.id))
  );
  // 只有頁面載入後第一次載入清單時自動選對話；之後（例如按了「新增對話」、停在空白畫面）不自動跳走
  let autoSelectOnLoad = true;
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
        const fetched: ConversationItem[] = await res.json();
        // D-063：後端不列出「還沒有任何訊息的新對話」；這次頁面建立、還沒送出訊息的隱藏對話保留在本機清單
        // （仍不顯示在左側），讓目前對話的標題、模式等資訊不因重新載入清單而遺失
        const keptHidden = conversations.value.filter(
          (c) => hiddenConvIds.value.has(c.id) && !fetched.some((f) => f.id === c.id)
        );
        conversations.value = keptHidden.length > 0 ? [...keptHidden, ...fetched] : fetched;
        // D-057：後端已依第一則訊息改名的隱藏對話，改為顯示（例如生圖、PDF 功能完成後重新載入清單）
        const renamed = conversations.value.filter(
          (c) => hiddenConvIds.value.has(c.id) && c.title !== DEFAULT_TITLE
        );
        if (renamed.length > 0) {
          const next = new Set(hiddenConvIds.value);
          renamed.forEach((c) => next.delete(c.id));
          hiddenConvIds.value = next;
        }
        // 目前對話的標題跟著後端更新（第一則訊息送出後顯示系統產生的標題）
        if (activeConvId.value !== null) {
          const active = conversations.value.find((c) => c.id === activeConvId.value);
          if (active) activeConvTitle.value = active.title;
        }
        const shouldAutoSelect = autoSelectOnLoad;
        autoSelectOnLoad = false;
        if (shouldAutoSelect && conversations.value.length > 0 && !activeConvId.value) {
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

  /**
   * D-057：左側「新增對話」按鈕。只回到空白畫面（不呼叫後端、不加到清單），
   * 等使用者送出第一則訊息時才由 createNewConversation 建立對話。
   */
  function startNewConversation() {
    autoSelectOnLoad = false;
    pendingRestoreId = null;
    activeConvId.value = null;
    activeConvTitle.value = DEFAULT_TITLE;
    deps.clearGlobalError();
    deps.resetConversationUi();
  }

  /**
   * 在後端建立對話並切過去（送出第一則訊息、附圖、上傳 PDF 等需要對話 id 時才呼叫）。
   * D-057：新對話先不顯示在左側清單，第一則訊息送出後（revealConversation 或後端已改名）才顯示。
   */
  async function createNewConversation() {
    try {
      autoSelectOnLoad = false;
      const modeId = deps.getNewConversationModeId?.() ?? null;
      const res = await fetch('/api/conversations', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: DEFAULT_TITLE, ...(modeId !== null ? { mode_id: modeId } : {}) }),
      });
      if (res.ok) {
        const newConv: ConversationItem = await res.json();
        hiddenConvIds.value = new Set(hiddenConvIds.value).add(newConv.id);
        messagesByConv.value = { ...messagesByConv.value, [newConv.id]: [] };
        activeConvId.value = newConv.id;
        activeConvTitle.value = newConv.title || DEFAULT_TITLE;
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

  /**
   * D-057：第一則訊息已寫入（串流收到 meta）時呼叫：讓對話出現在左側清單，
   * 並重新載入清單取得後端依訊息內容產生的標題。不是隱藏中的對話則不做事。
   */
  async function revealConversation(id: number) {
    if (!hiddenConvIds.value.has(id)) return;
    const next = new Set(hiddenConvIds.value);
    next.delete(id);
    hiddenConvIds.value = next;
    await loadConversations();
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
        if (hiddenConvIds.value.has(id)) {
          const next = new Set(hiddenConvIds.value);
          next.delete(id);
          hiddenConvIds.value = next;
        }
        const { [id]: _m, ...restMsgs } = messagesByConv.value;
        messagesByConv.value = restMsgs;
        conversations.value = conversations.value.filter(c => c.id !== id);
        if (activeConvId.value === id) {
          // D-057：切到左側清單看得到的下一個對話（不切到還沒送出訊息的隱藏對話）
          if (sidebarConversations.value.length > 0) {
            await selectConversation(sidebarConversations.value[0].id);
          } else {
            activeConvId.value = null;
            activeConvTitle.value = DEFAULT_TITLE;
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
  };
}
