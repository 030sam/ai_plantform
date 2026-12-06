/**
 * 重新整理後回到原本的畫面（PO 2026-12-05）
 * - 只有「重新整理」（F5／Ctrl+R）才還原：同一個分頁的 sessionStorage 記著上次的分頁與對話。
 * - 重新開啟（關掉分頁再開、重新執行 start.bat 開的新分頁）時 sessionStorage 是空的，從首頁開始。
 * - 讀不到瀏覽器資訊（測試環境、隱私模式）就當作不是重新整理，照原本的方式從首頁開始。
 */
export const RESTORE_TAB_KEY = 'ai_platform_restore_tab';
export const RESTORE_CONV_KEY = 'ai_platform_restore_conv_id';

export function isPageReload(): boolean {
  try {
    const entries = typeof performance?.getEntriesByType === 'function' ? performance.getEntriesByType('navigation') : [];
    const nav = entries[0] as PerformanceNavigationTiming | undefined;
    return nav?.type === 'reload';
  } catch {
    return false;
  }
}

export function readRestoreValue(key: string): string | null {
  try {
    return sessionStorage.getItem(key);
  } catch {
    return null;
  }
}

export function writeRestoreValue(key: string, value: string | null): void {
  try {
    if (value === null) sessionStorage.removeItem(key);
    else sessionStorage.setItem(key, value);
  } catch {
    // 寫不進去只是重新整理後回到首頁，不影響使用
  }
}

/** 重新整理時才回傳上次記下的值，否則回傳 null */
export function restoredValue(key: string): string | null {
  return isPageReload() ? readRestoreValue(key) : null;
}
