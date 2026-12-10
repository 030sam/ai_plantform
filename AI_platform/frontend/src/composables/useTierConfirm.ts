import { ref, computed, type Ref } from 'vue';

/**
 * D-034：一般聊天超過長上下文門檻時，需使用者按「同意並送出」才會以階梯價執行
 * （D-063，自 ChatView.vue 抽出；行為不變）。每個對話各自記一筆待確認。
 */
export interface PendingTierConfirm {
  text: string;
  model: string;
  keyId: number | null;
  detail: Record<string, any> | null;
  message: string;
  /** D-048：重跑／重新生成／編輯被要求同意時，按「同意並送出」改為重送那個動作 */
  retry?: () => void;
}

export interface TierConfirmDeps {
  activeConvId: Ref<number | null>;
  isStreaming: () => boolean;
  inputText: Ref<string>;
  selectedModel: Ref<string>;
  selectedKeyId: Ref<number | null>;
  /** 同意後重新送出輸入框的文字（ChatView.sendMessage） */
  sendMessage: () => Promise<void>;
}

export function useTierConfirm(deps: TierConfirmDeps) {
  const { activeConvId, inputText, selectedModel, selectedKeyId } = deps;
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

  /** 後端回 TIERED_PRICE_CONFIRM_REQUIRED 時記下待確認的內容（尚未建立訊息、未呼叫模型） */
  function setTierConfirm(convId: number, pending: PendingTierConfirm) {
    pendingTierConfirms.value = {
      ...pendingTierConfirms.value,
      [convId]: pending,
    };
  }

  /** sendMessage 取用「這次送出已同意階梯價」的旗標（取用後清掉，只用一次） */
  function takeConfirmTieredForNextSend(): boolean {
    const v = confirmTieredForNextSend;
    confirmTieredForNextSend = false;
    return v;
  }

  function formatTierUsd(val: unknown): string {
    const n = Number(val);
    return Number.isFinite(n) ? `$${n.toFixed(4)}` : '未提供';
  }

  async function agreeTierConfirm() {
    const convId = activeConvId.value;
    const pending = activeTierConfirm.value;
    if (convId === null || !pending || deps.isStreaming()) return;
    clearTierConfirm(convId);
    if (pending.retry) {
      pending.retry();
      return;
    }
    inputText.value = pending.text;
    // 若使用者在確認前換了模型或金鑰，同意不沿用；後端會依新設定重新判斷是否需要確認
    confirmTieredForNextSend = pending.model === selectedModel.value && pending.keyId === selectedKeyId.value;
    await deps.sendMessage();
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

  return {
    activeTierConfirm,
    clearTierConfirm,
    setTierConfirm,
    takeConfirmTieredForNextSend,
    formatTierUsd,
    agreeTierConfirm,
    cancelTierConfirm,
  };
}
