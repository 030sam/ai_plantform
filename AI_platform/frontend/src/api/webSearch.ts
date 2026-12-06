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
  /** 實際送到 Tavily 的關鍵字 */
  query: string;
  /** D-053：使用者原本的文字（整理前） */
  original_query?: string;
  /** D-053：model = 模型整理過；original = 模型沒給出關鍵字，改用原文字；off = 沒開整理 */
  query_source?: 'model' | 'original' | 'off';
  sources?: WebSearchSource[];
}

/** 搜尋相關的請求欄位（/chat 的 web_search） */
export interface WebSearchRequestOption {
  key_id?: number;
  /** D-053：先讓模型整理搜尋關鍵字（預設開） */
  rewrite_query: boolean;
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
