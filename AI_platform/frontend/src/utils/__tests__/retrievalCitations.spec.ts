import { describe, it, expect } from 'vitest';
import { retrievalPageRanges, formatPageRanges } from '../retrievalCitations';

// D-063：長文件問答的引用頁碼（純函式，不連網）

describe('retrievalPageRanges', () => {
  it('依頁碼排序，重疊或相連的範圍合併', () => {
    const ranges = retrievalPageRanges({
      passages: [
        { page_start: 12, page_end: 12, score: 0.9 },
        { page_start: 3, page_end: 4, score: 0.88 },
        { page_start: 4, page_end: 5, score: 0.85 },
        { page_start: 20, page_end: 20, score: 0.83 },
        { page_start: 13, page_end: 13, score: 0.83 },
      ],
    });
    expect(ranges).toEqual([
      { start: 3, end: 5 },
      { start: 12, end: 13 },
      { start: 20, end: 20 },
    ]);
    expect(formatPageRanges(ranges)).toBe('第 3–5、12–13、20 頁');
  });

  it('缺 page_end 時當成單頁；無效值略過', () => {
    const ranges = retrievalPageRanges({
      passages: [{ page_start: 7 }, { page_start: null, page_end: null }, { page_start: 0 }, null, { page_start: 'x' }],
    });
    expect(ranges).toEqual([{ start: 7, end: 7 }]);
    expect(formatPageRanges(ranges)).toBe('第 7 頁');
  });

  it('沒有檢索資料時回傳空', () => {
    expect(retrievalPageRanges(undefined)).toEqual([]);
    expect(retrievalPageRanges({})).toEqual([]);
    expect(retrievalPageRanges({ passages: 'bad' })).toEqual([]);
    expect(formatPageRanges([])).toBe('');
  });
});
