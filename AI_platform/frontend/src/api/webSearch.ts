/**
 * 網頁搜尋（第三階段模組 F，D-050，Tavily）
 * 搜尋本身在 /chat 帶 web_search 時由後端執行；這裡只查「有沒有 Tavily 金鑰、本月搜尋幾次」。
 */
export interface WebSearchKey {
  id: number;
  alias: string;
  key_last4: string;
}

export interface WebSearchStatus {
  provider: string;
  configured: boolean;
  keys: WebSearchKey[];
  /** 本月已成功搜尋次數（本機 usage_logs 計數，實際額度以 Tavily 網站為準） */
  month_count: number;
  month_start_utc: string;
  free_monthly_credits: number;
  max_results: number;
  query_max_chars: number;
}

export interface WebSearchSource {
  index: number;
  title: string;
  url: string;
}

export interface WebSearchMeta {
  provider: string;
  query: string;
  sources?: WebSearchSource[];
}

export async function fetchWebSearchStatus(): Promise<WebSearchStatus | null> {
  try {
    const res = await fetch('/api/web-search/status');
    if (!res.ok) return null;
    const data = await res.json();
    if (!data || typeof data !== 'object' || !Array.isArray(data.keys)) return null;
    return data as WebSearchStatus;
  } catch {
    return null;
  }
}

/** 只允許 http(s) 連結（後端已過濾，前端再擋一次） */
export function isSafeSourceUrl(url: unknown): url is string {
  if (typeof url !== 'string') return false;
  return /^https?:\/\/[^\s]+$/i.test(url.trim());
}

/** 搜尋相關的錯誤（訊息沒有建立），前端要把文字放回輸入框 */
export function isWebSearchErrorCode(code: unknown): boolean {
  return typeof code === 'string' && code.startsWith('WEB_SEARCH_');
}
