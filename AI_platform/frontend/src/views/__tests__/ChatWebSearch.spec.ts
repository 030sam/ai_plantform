import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ChatView from '../ChatView.vue';

/**
 * T-F-F（D-050）：網頁搜尋（Tavily）
 * - 「搜尋」預設關閉；開啟時顯示會送到 Tavily 的說明與本月次數，送出帶 web_search，成功後自動關閉
 * - 回答下面顯示來源（新分頁開啟），問題標示「已搜尋網頁」
 * - Tavily 金鑰不出現在對話的金鑰選單
 * - 沒有 Tavily 金鑰時說明並停用送出
 * - 搜尋失敗（訊息沒建立）：顯示原因、文字放回輸入框、搜尋維持開啟
 * - 生圖與搜尋不能同時開
 * - D-053：「先讓模型整理搜尋關鍵字」預設勾選、送出帶 rewrite_query、記在這台瀏覽器；回答下面顯示實際的搜尋關鍵字
 * - D-053：整理關鍵字時模型回錯誤（訊息沒建立）：文字放回輸入框
 */

type Msg = Record<string, any>;

function sse(events: Array<{ event: string; data: unknown }>): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  const payload = events.map((ev) => `event: ${ev.event}\ndata: ${JSON.stringify(ev.data)}\n\n`).join('');
  return new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(payload));
      controller.close();
    },
  });
}

const SOURCES = [
  { index: 1, title: '台北市政府跨年資訊', url: 'https://example.gov.tw/countdown' },
  { index: 2, title: '新聞報導', url: 'https://news.example.com/a' },
];

describe('ChatView.vue 網頁搜尋（D-050）', () => {
  let store: Record<string, string> = {};
  let messages: Msg[] = [];
  let chatBodies: any[] = [];
  let statusCalls = 0;
  let monthCount = 3;
  let searchKeys: Array<{ id: number; alias: string; key_last4: string }> = [];
  let chatHandler: (body: any) => Promise<Response>;

  const json = (data: unknown, status = 200) =>
    new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

  function successChat(body: any): Response {
    const text = body.content_blocks[0].text;
    const search = body.web_search
      ? body.web_search.rewrite_query
        ? { provider: 'tavily', query: '2026 台北 跨年 活動', original_query: text, query_source: 'model' }
        : { provider: 'tavily', query: text, original_query: text, query_source: 'off' }
      : null;
    messages = [
      {
        id: 1,
        conversation_id: 1,
        role: 'user',
        status: 'completed',
        content_blocks: body.content_blocks,
        metadata: search ? { web_search: search } : null,
        created_at: '2026-12-02T10:00:00Z',
      },
      {
        id: 2,
        conversation_id: 1,
        role: 'assistant',
        status: 'completed',
        model: body.model,
        content_blocks: [{ type: 'text', text: '依據搜尋結果 [1]，有煙火與演唱會。' }],
        metadata: search ? { web_search: { ...search, sources: [...SOURCES, { index: 3, title: '壞連結', url: 'javascript:alert(1)' }] } } : null,
        created_at: '2026-12-02T10:00:03Z',
      },
    ];
    if (search) monthCount += 1;
    return new Response(
      sse([
        { event: 'meta', data: { user_message_id: 1, assistant_message_id: 2, ...(search ? { web_search: { ...search, sources: SOURCES } } : {}) } },
        { event: 'delta', data: { text: '依據搜尋結果 [1]，有煙火與演唱會。' } },
        { event: 'usage', data: { input_tokens: 900, output_tokens: 20, is_estimated: false } },
        { event: 'done', data: { status: 'completed' } },
      ]),
      { status: 200, headers: { 'Content-Type': 'text/event-stream' } }
    );
  }

  beforeEach(() => {
    vi.restoreAllMocks();
    messages = [];
    chatBodies = [];
    statusCalls = 0;
    monthCount = 3;
    searchKeys = [{ id: 11, alias: 'Tavily 免費', key_last4: '7890' }];
    chatHandler = async (body) => successChat(body);
    store = {
      ai_platform_selected_model: 'gemini-3.5-flash-lite',
      ai_platform_selected_key_id: '7',
    };
    Object.defineProperty(window, 'localStorage', {
      value: {
        getItem: vi.fn((key: string) => store[key] ?? null),
        setItem: vi.fn((key: string, val: string) => {
          store[key] = val;
        }),
        removeItem: vi.fn((key: string) => {
          delete store[key];
        }),
        clear: vi.fn(() => {
          store = {};
        }),
      },
      writable: true,
      configurable: true,
    });
    if (!HTMLElement.prototype.scrollIntoView) {
      HTMLElement.prototype.scrollIntoView = vi.fn();
    }

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      if (url === '/api/conversations' && method === 'GET') {
        return json([{ id: 1, title: '搜尋', is_pinned: false, updated_at: '2026-12-02T09:00:00Z' }]);
      }
      if (url === '/api/conversations/1/messages') return json(messages);
      if (url === '/api/keys') {
        return json([
          { id: 7, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free' },
          { id: 11, alias: 'Tavily 免費', provider: 'tavily', billing_mode: 'free' },
        ]);
      }
      if (url === '/api/web-search/status') {
        statusCalls += 1;
        return json({
          provider: 'tavily',
          configured: searchKeys.length > 0,
          keys: searchKeys,
          month_count: monthCount,
          month_start_utc: '2026-11-30T16:00:00+00:00',
          free_monthly_credits: 1000,
          max_results: 5,
          query_max_chars: 400,
        });
      }
      if (url === '/api/conversations/1/chat' && method === 'POST') {
        const body = JSON.parse(String(init?.body));
        chatBodies.push(body);
        return chatHandler(body);
      }
      if (/quick-replies$/.test(url)) return json({ items: [] });
      return json({});
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('預設關閉；開啟後顯示說明與本月次數，送出帶 web_search，成功後關閉並顯示來源', async () => {
    const wrapper = mount(ChatView);
    await flushPromises();

    // Tavily 金鑰不在對話的金鑰選單
    expect(wrapper.findAll('option').some((o) => o.text().includes('Tavily'))).toBe(false);

    const toggle = wrapper.find('[data-testid="web-search-toggle"]');
    expect(toggle.text()).toContain('搜尋：關');
    expect(wrapper.find('[data-testid="web-search-panel"]').exists()).toBe(false);
    expect(statusCalls).toBe(0);

    await toggle.trigger('click');
    await flushPromises();
    expect(toggle.text()).toContain('搜尋：開');
    expect(statusCalls).toBe(1);
    expect(wrapper.find('[data-testid="web-search-note"]').text()).toContain('Tavily');
    expect(wrapper.find('[data-testid="web-search-count"]').text()).toContain('本月已搜尋 3 次');
    // D-053：預設先讓模型整理關鍵字
    const rewriteBox = wrapper.find('[data-testid="web-search-rewrite"]');
    expect((rewriteBox.element as HTMLInputElement).checked).toBe(true);
    expect(wrapper.find('[data-testid="web-search-note"]').text()).toContain('整理成一行搜尋關鍵字');

    await wrapper.find('textarea').setValue('2026 台北跨年活動');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();
    await flushPromises();

    expect(chatBodies).toHaveLength(1);
    expect(chatBodies[0].web_search).toEqual({ key_id: 11, rewrite_query: true });
    expect(chatBodies[0].api_key_id).toBe(7);

    // 每則訊息手動開啟：成功後自動關閉，並更新本月次數
    expect(wrapper.find('[data-testid="web-search-toggle"]').text()).toContain('搜尋：關');
    expect(statusCalls).toBeGreaterThanOrEqual(2);

    expect(wrapper.find('[data-testid="web-search-tag"]').text()).toContain('已搜尋網頁');
    const sources = wrapper.find('[data-testid="message-sources"]');
    expect(sources.exists()).toBe(true);
    const links = sources.findAll('a');
    expect(links).toHaveLength(2); // javascript: 連結不顯示
    expect(links[0].attributes('href')).toBe('https://example.gov.tw/countdown');
    expect(links[0].attributes('target')).toBe('_blank');
    expect(links[0].attributes('rel')).toContain('noopener');
    expect(sources.text()).toContain('[1]');
    expect(sources.text()).toContain('台北市政府跨年資訊');
    expect(wrapper.find('[data-testid="message-search-query"]').text()).toBe('搜尋關鍵字（模型整理）：2026 台北 跨年 活動');

    // 下一則訊息沒開搜尋就不帶 web_search
    await wrapper.find('textarea').setValue('謝謝');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();
    await flushPromises();
    expect(chatBodies).toHaveLength(2);
    expect(chatBodies[1].web_search).toBeUndefined();
  });

  it('沒有 Tavily 金鑰時說明並停用送出', async () => {
    searchKeys = [];
    const wrapper = mount(ChatView);
    await flushPromises();
    await wrapper.find('[data-testid="web-search-toggle"]').trigger('click');
    await flushPromises();
    expect(wrapper.find('[data-testid="web-search-note"]').text()).toContain('還沒有 Tavily 金鑰');
    await wrapper.find('textarea').setValue('一個問題');
    expect(wrapper.find('.send-btn').attributes('disabled')).toBeDefined();
    expect(chatBodies).toHaveLength(0);
  });

  it('搜尋失敗（訊息沒建立）時顯示原因、文字放回輸入框、搜尋維持開啟', async () => {
    chatHandler = async () =>
      json(
        {
          detail: {
            error: {
              code: 'WEB_SEARCH_QUOTA_EXHAUSTED',
              http_status: 402,
              provider: 'tavily',
              message: 'Tavily 本月額度已用完',
              details: { phase: 'web_search' },
            },
          },
        },
        402
      );
    const wrapper = mount(ChatView);
    await flushPromises();
    await wrapper.find('[data-testid="web-search-toggle"]').trigger('click');
    await flushPromises();
    await wrapper.find('textarea').setValue('今天的新聞');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();
    await flushPromises();

    expect(chatBodies).toHaveLength(1);
    expect(wrapper.find('.error-banner').text()).toContain('Tavily 本月額度已用完');
    expect((wrapper.find('textarea').element as HTMLTextAreaElement).value).toBe('今天的新聞');
    expect(wrapper.find('[data-testid="web-search-toggle"]').text()).toContain('搜尋：開');
  });

  it('D-053：取消「先讓模型整理搜尋關鍵字」後直接用原文字搜尋，選擇記在這台瀏覽器', async () => {
    const wrapper = mount(ChatView);
    await flushPromises();
    await wrapper.find('[data-testid="web-search-toggle"]').trigger('click');
    await flushPromises();
    const rewriteBox = wrapper.find('[data-testid="web-search-rewrite"]');
    (rewriteBox.element as HTMLInputElement).checked = false;
    await rewriteBox.trigger('change');
    await flushPromises();
    expect(store.ai_platform_web_search_rewrite).toBe('off');
    expect(wrapper.find('[data-testid="web-search-note"]').text()).toContain('直接送到 Tavily');

    await wrapper.find('textarea').setValue('2026 台北跨年活動');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();
    await flushPromises();
    expect(chatBodies[0].web_search).toEqual({ key_id: 11, rewrite_query: false });
    expect(wrapper.find('[data-testid="message-search-query"]').text()).toBe('搜尋關鍵字：2026 台北跨年活動');

    // 下次打開仍是不整理
    wrapper.unmount();
    const again = mount(ChatView);
    await flushPromises();
    await again.find('[data-testid="web-search-toggle"]').trigger('click');
    await flushPromises();
    expect((again.find('[data-testid="web-search-rewrite"]').element as HTMLInputElement).checked).toBe(false);
  });

  it('D-053：整理關鍵字時模型回錯誤，文字放回輸入框', async () => {
    chatHandler = async () =>
      json(
        {
          detail: {
            error: {
              code: 'WEB_SEARCH_QUERY_FAILED',
              http_status: 429,
              provider: 'gemini',
              message: '整理搜尋關鍵字時模型回傳錯誤（請求太頻繁），這則訊息沒有送出，也還沒用掉搜尋額度。',
              upstream_message: 'Resource exhausted',
              retry_after_seconds: 20,
              details: { phase: 'search_query', upstream_code: 'RATE_LIMITED' },
            },
          },
        },
        429
      );
    const wrapper = mount(ChatView);
    await flushPromises();
    await wrapper.find('[data-testid="web-search-toggle"]').trigger('click');
    await flushPromises();
    await wrapper.find('textarea').setValue('它幾點開始？');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();
    await flushPromises();

    expect(wrapper.find('.error-banner').text()).toContain('整理搜尋關鍵字時模型回傳錯誤');
    expect((wrapper.find('textarea').element as HTMLTextAreaElement).value).toBe('它幾點開始？');
    expect(wrapper.find('[data-testid="web-search-toggle"]').text()).toContain('搜尋：開');
  });

  it('開啟生圖會關閉搜尋', async () => {
    const wrapper = mount(ChatView);
    await flushPromises();
    await wrapper.find('[data-testid="web-search-toggle"]').trigger('click');
    await flushPromises();
    expect(wrapper.find('[data-testid="web-search-panel"]').exists()).toBe(true);

    await wrapper.find('[data-testid="image-gen-toggle"]').trigger('click');
    expect(wrapper.find('[data-testid="web-search-toggle"]').text()).toContain('搜尋：關');
    expect(wrapper.find('[data-testid="web-search-panel"]').exists()).toBe(false);
  });
});
