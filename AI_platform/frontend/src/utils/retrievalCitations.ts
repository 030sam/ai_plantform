/**
 * D-063（D-041 第 8 點後續）：長文件問答的回答下方列出引用頁碼。
 * 資料來源是 assistant 訊息的 metadata.retrieval.passages（後端只記頁碼與分數，不含原文，#22）。
 */

export interface RetrievalPassageMeta {
  page_start?: number | null;
  page_end?: number | null;
  score?: number | null;
}

export interface PageRange {
  start: number;
  end: number;
}

function toPage(v: unknown): number | null {
  const n = typeof v === 'number' ? v : Number(v);
  return Number.isInteger(n) && n > 0 ? n : null;
}

/** 從 metadata.retrieval 取出頁碼範圍：去掉無效值、依頁碼排序，重疊或相連的範圍合併 */
export function retrievalPageRanges(retrieval: unknown): PageRange[] {
  const passages = (retrieval as { passages?: unknown } | null | undefined)?.passages;
  if (!Array.isArray(passages)) return [];
  const ranges: PageRange[] = [];
  for (const p of passages as RetrievalPassageMeta[]) {
    if (!p || typeof p !== 'object') continue;
    const start = toPage(p.page_start);
    const end = toPage(p.page_end) ?? start;
    if (start === null || end === null) continue;
    ranges.push({ start: Math.min(start, end), end: Math.max(start, end) });
  }
  ranges.sort((a, b) => a.start - b.start || a.end - b.end);
  const merged: PageRange[] = [];
  for (const r of ranges) {
    const last = merged[merged.length - 1];
    if (last && r.start <= last.end + 1) {
      last.end = Math.max(last.end, r.end);
    } else {
      merged.push({ ...r });
    }
  }
  return merged;
}

/** 顯示文字，例如「第 3–4、12、20 頁」；沒有頁碼回傳空字串 */
export function formatPageRanges(ranges: PageRange[]): string {
  if (ranges.length === 0) return '';
  const parts = ranges.map((r) => (r.start === r.end ? `${r.start}` : `${r.start}–${r.end}`));
  return `第 ${parts.join('、')} 頁`;
}
