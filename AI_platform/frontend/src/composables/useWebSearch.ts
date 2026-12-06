import { computed, ref, watch } from 'vue';
import { fetchWebSearchStatus, type WebSearchRequestOption, type WebSearchStatus } from '../api/webSearch';

/**
 * 網頁搜尋開關（第三階段模組 F，D-050）
 * - 預設關閉，每則訊息手動開啟：搜尋成功送出後自動關回去（D-045／14-phase3-tasks F）。
 * - 有多把 Tavily 金鑰時可以選一把，選擇記在這台瀏覽器。
 * - D-053：「先讓模型整理搜尋關鍵字」預設開，選擇記在這台瀏覽器（關掉就直接用原文字搜尋）。
 */
export const WEB_SEARCH_KEY_STORAGE_KEY = 'ai_platform_web_search_key_id';
export const WEB_SEARCH_REWRITE_STORAGE_KEY = 'ai_platform_web_search_rewrite';

function readSavedRewrite(): boolean {
  try {
    return localStorage.getItem(WEB_SEARCH_REWRITE_STORAGE_KEY) !== 'off';
  } catch {
    return true;
  }
}

function readSavedKeyId(): number | null {
  try {
    const raw = localStorage.getItem(WEB_SEARCH_KEY_STORAGE_KEY);
    const n = raw ? Number(raw) : NaN;
    return Number.isInteger(n) && n > 0 ? n : null;
  } catch {
    return null;
  }
}

export function useWebSearch() {
  const webSearchOn = ref(false);
  const webSearchStatus = ref<WebSearchStatus | null>(null);
  const webSearchKeyId = ref<number | null>(readSavedKeyId());
  const webSearchRewrite = ref<boolean>(readSavedRewrite());

  watch(webSearchRewrite, (val) => {
    try {
      localStorage.setItem(WEB_SEARCH_REWRITE_STORAGE_KEY, val ? 'on' : 'off');
    } catch {
      // ignore
    }
  });

  watch(webSearchKeyId, (val) => {
    try {
      if (val === null) localStorage.removeItem(WEB_SEARCH_KEY_STORAGE_KEY);
      else localStorage.setItem(WEB_SEARCH_KEY_STORAGE_KEY, String(val));
    } catch {
      // ignore
    }
  });

  const webSearchReady = computed(() => !!webSearchStatus.value?.configured);

  /** 實際要用的金鑰：記住的那把還在就用它，否則用第一把（後端同樣預設最早建立的那把） */
  const effectiveSearchKeyId = computed<number | null>(() => {
    const keys = webSearchStatus.value?.keys ?? [];
    if (webSearchKeyId.value !== null && keys.some((k) => k.id === webSearchKeyId.value)) return webSearchKeyId.value;
    return keys.length > 0 ? keys[0].id : null;
  });

  async function refreshWebSearchStatus() {
    webSearchStatus.value = await fetchWebSearchStatus();
  }

  /** /chat 的 web_search 欄位；沒開時回 undefined */
  function webSearchRequestOption(): WebSearchRequestOption | undefined {
    if (!webSearchOn.value) return undefined;
    const keyId = effectiveSearchKeyId.value;
    const rewrite_query = webSearchRewrite.value;
    return keyId !== null ? { key_id: keyId, rewrite_query } : { rewrite_query };
  }

  return {
    webSearchOn,
    webSearchStatus,
    webSearchKeyId,
    webSearchRewrite,
    webSearchReady,
    effectiveSearchKeyId,
    refreshWebSearchStatus,
    webSearchRequestOption,
  };
}
