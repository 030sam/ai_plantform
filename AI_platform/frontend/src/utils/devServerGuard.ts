/**
 * D-070：Vite 開發伺服器（127.0.0.1:5173）的跨站請求防護（vite.config.ts 的外掛會用到）。
 *
 * 只綁 127.0.0.1 擋不住「使用者瀏覽器裡的其他網頁」：任何網站都能用 <img src> 或 fetch(no-cors)
 * 叫 127.0.0.1:5173 做事，例如 /__open-in-editor?file=... 會讓 Vite 在你的電腦上開啟編輯器打開指定的檔案。
 * 瀏覽器會在每個請求標上 Sec-Fetch-Site；本機介面自己載入的是 same-origin，網址列直接開的是 none。
 *
 * 規則：
 * - Sec-Fetch-Site 是 cross-site 或 same-site（例如 localhost:3000 的網頁）→ 擋
 * - 例外：一般「點連結打開頁面」（Sec-Fetch-Mode: navigate、Sec-Fetch-Dest: document）仍可開啟首頁，
 *   但 /__open-in-editor 與 /@fs/ 這類開發用的路徑一律擋
 * - 沒有這些標頭（命令列工具、測試）→ 不擋
 */

type HeaderValue = string | string[] | undefined;

const BLOCKED_SITES = new Set(['cross-site', 'same-site']);
const DEV_ONLY_PREFIXES = ['/__open-in-editor', '/@fs/', '/@id/', '/__vite', '/@vite/'];

function headerText(value: HeaderValue): string {
  const raw = Array.isArray(value) ? value[0] : value;
  return (raw || '').trim().toLowerCase();
}

export function isBlockedDevRequest(headers: Record<string, HeaderValue>, url: string | undefined): boolean {
  const site = headerText(headers['sec-fetch-site']);
  if (!BLOCKED_SITES.has(site)) return false;
  const path = url || '/';
  const isDevPath = DEV_ONLY_PREFIXES.some((prefix) => path.startsWith(prefix));
  const isPageNavigation =
    headerText(headers['sec-fetch-mode']) === 'navigate' && headerText(headers['sec-fetch-dest']) === 'document';
  return isDevPath || !isPageNavigation;
}
