import { computed, ref } from 'vue';
import { checkThinkingSupport, type ThinkingSupport, type ThinkingTarget } from '../api/thinking';

/**
 * D-052 → D-059：「思考」開關（記在這台瀏覽器，預設開）。
 * - 換模型／金鑰／自架網址時向後端查「這個模型能不能思考」（後端只讀已知能力資訊，不發訊息測試）；
 *   能思考才顯示開關，模型固定會思考時開關鎖定為「固定開」。
 * - 開啟時送出 thinking: true；後端會再判斷一次，依供應商送對的參數（不支援的模型忽略），
 *   所以「換模型再跑」等用別的模型的動作也直接帶使用者的偏好即可。
 * - 思考過程不論開關，只要模型有回傳就會顯示。
 * - D-072：使用者在「模式設定 > 思考模式設定」強制開啟的模型，開關鎖定為「強制開」。
 */
export const THINKING_STORAGE_KEY = 'ai_platform_thinking';

/** 與後端 services/reasoning.py 的名稱規則相同：模型名稱含 gemma-4／gemma4（不含 gemma-40 等） */
const GEMMA4_NAME_RE = /gemma[-_ .:]?4(?![0-9])/i;

export function isGemma4Model(model: string | null | undefined): boolean {
  return GEMMA4_NAME_RE.test(model || '');
}

function readStored(): boolean {
  try {
    return localStorage.getItem(THINKING_STORAGE_KEY) !== '0';
  } catch {
    return true;
  }
}

export function useThinking() {
  const thinkingOn = ref<boolean>(readStored());
  /** 目前選的模型的思考能力；查詢中或查不到時為 null（不顯示開關） */
  const thinkingSupport = ref<ThinkingSupport | null>(null);
  let seq = 0;

  const thinkingSupported = computed(() => thinkingSupport.value?.supports_thinking === true);
  /** 模型固定會思考（無法關閉） */
  const thinkingLocked = computed(() => thinkingSupported.value && thinkingSupport.value?.can_disable === false);
  /** D-072：設定頁強制開啟 */
  const thinkingForced = computed(() => thinkingSupported.value && thinkingSupport.value?.forced === true);

  function toggleThinking() {
    if (thinkingLocked.value) return;
    thinkingOn.value = !thinkingOn.value;
    try {
      localStorage.setItem(THINKING_STORAGE_KEY, thinkingOn.value ? '1' : '0');
    } catch {
      // ignore
    }
  }

  async function refreshThinkingSupport(target: ThinkingTarget): Promise<void> {
    const current = ++seq;
    if (!target.model || !target.model.trim()) {
      thinkingSupport.value = null;
      return;
    }
    // 查詢中先保留上一次的結果（避免換金鑰清單時按鈕閃一下），結果回來再換
    try {
      const info = await checkThinkingSupport(target);
      if (current === seq) thinkingSupport.value = info;
    } catch {
      // 查不到就當作不支援（不顯示開關），不打擾使用者
      if (current === seq) thinkingSupport.value = null;
    }
  }

  return {
    thinkingOn,
    toggleThinking,
    thinkingSupport,
    thinkingSupported,
    thinkingLocked,
    thinkingForced,
    refreshThinkingSupport,
  };
}
