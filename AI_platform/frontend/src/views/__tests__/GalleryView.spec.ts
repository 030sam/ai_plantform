import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import GalleryView from '../GalleryView.vue';

/**
 * T-E-G（D-049）：圖片庫
 * - 預設列出生成的圖片（提示詞、對話名稱）；切換來源與對話時重新查詢
 * - 刪除要按兩次確認，刪除後從列表移除
 * - 沒有圖片時顯示說明
 */

function item(id: number, prompt: string | null, source = 'generated', conversationId = 1) {
  return {
    attachment_id: id,
    conversation_id: conversationId,
    conversation_title: `對話${conversationId}`,
    message_id: id + 100,
    source,
    prompt,
    filename: `圖${id}.png`,
    mime_type: 'image/png',
    file_size_bytes: 2048,
    created_at: '2026-12-02T10:00:00Z',
  };
}

describe('GalleryView.vue 圖片庫（D-049）', () => {
  let imageQueries: URLSearchParams[] = [];
  let deleted: number[] = [];
  let pages: Record<string, any>;

  const json = (data: unknown, status = 200) =>
    new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

  beforeEach(() => {
    vi.restoreAllMocks();
    imageQueries = [];
    deleted = [];
    pages = {
      generated: { items: [item(2, '森林'), item(1, '海')], total: 2 },
      upload: { items: [item(5, null, 'upload', 2)], total: 1 },
      all: { items: [], total: 0 },
    };
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      if (url === '/api/conversations') {
        return json([
          { id: 1, title: '對話1' },
          { id: 2, title: '對話2' },
        ]);
      }
      if (url.startsWith('/api/images?')) {
        const qs = new URLSearchParams(url.split('?')[1]);
        imageQueries.push(qs);
        return json(pages[qs.get('source') || 'generated']);
      }
      const del = url.match(/^\/api\/attachments\/(\d+)$/);
      if (del && method === 'DELETE') {
        deleted.push(Number(del[1]));
        return new Response(null, { status: 204 });
      }
      return json({});
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('預設列出生成的圖片，切換來源與對話會重新查詢', async () => {
    const wrapper = mount(GalleryView);
    await flushPromises();

    expect(imageQueries[0].get('source')).toBe('generated');
    expect(imageQueries[0].get('conversation_id')).toBeNull();
    const cards = wrapper.findAll('[data-testid="gallery-item"]');
    expect(cards).toHaveLength(2);
    expect(cards[0].text()).toContain('森林');
    expect(cards[0].text()).toContain('對話1');
    expect(cards[0].find('img').attributes('src')).toBe('/api/attachments/2/content');

    await wrapper.find('[data-testid="gallery-source"]').setValue('upload');
    await flushPromises();
    expect(imageQueries[imageQueries.length - 1].get('source')).toBe('upload');
    const uploadCards = wrapper.findAll('[data-testid="gallery-item"]');
    expect(uploadCards).toHaveLength(1);
    expect(uploadCards[0].text()).toContain('圖5.png'); // 沒有提示詞時顯示檔名
    expect(uploadCards[0].text()).toContain('上傳');

    await wrapper.find('[data-testid="gallery-conversation"]').setValue('2');
    await flushPromises();
    expect(imageQueries[imageQueries.length - 1].get('conversation_id')).toBe('2');

    await wrapper.find('[data-testid="gallery-source"]').setValue('all');
    await flushPromises();
    expect(wrapper.find('[data-testid="gallery-empty"]').text()).toContain('沒有符合條件的圖片');
  });

  it('刪除要按兩次確認，刪除後從列表移除', async () => {
    const wrapper = mount(GalleryView);
    await flushPromises();

    const btn = wrapper.findAll('[data-testid="gallery-delete"]')[0];
    await btn.trigger('click');
    expect(deleted).toEqual([]);
    expect(btn.text()).toContain('再按一次確定刪除');

    await btn.trigger('click');
    await flushPromises();
    expect(deleted).toEqual([2]);
    const cards = wrapper.findAll('[data-testid="gallery-item"]');
    expect(cards).toHaveLength(1);
    expect(cards[0].text()).toContain('海');
  });

  it('沒有生成的圖片時顯示說明', async () => {
    pages.generated = { items: [], total: 0 };
    const wrapper = mount(GalleryView);
    await flushPromises();
    expect(wrapper.find('[data-testid="gallery-empty"]').text()).toContain('在對話室按「生圖」開始');
  });
});
