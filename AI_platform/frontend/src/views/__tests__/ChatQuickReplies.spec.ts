import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ChatView from '../ChatView.vue';

/**
 * T-P3-46（P3-38，D-047）：情境式快捷欄（模型建議）
 * - 回覆完成後請模型建議下一步，顯示按鈕；點按鈕把內容放進輸入框（不直接送出）
 * - 開關關閉時不呼叫、不顯示，並記在 localStorage
 * - 歷史訊息已有建議時直接顯示，不再呼叫
 * - 建議失敗只在快捷欄顯示一行，不影響回答
 * - 送出新訊息時中止還在產生的建議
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

const ITEMS = [
  { label: '舉個例子', prompt: '請針對剛才的回答舉一個具體例子。' },
  { label: '整理重點', prompt: '請把剛才的回答整理成三點重點。' },
];

describe('ChatView.vue 情境式快捷欄（D-047）', () => {
  let store: Record<string, string> = {};
  let messages: Msg[] = [];
  let nextId = 1;
  let quickReplyCalls: Array<{ url: string; body: any; signal?: AbortSignal | null }> = [];
  let chatBodies: any[] = [];
  let quickReplyHandler: (url: string, init?: RequestInit) => Promise<Response>;

  const json = (data: unknown, status = 200) =>
    new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

  beforeEach(() => {
    vi.restoreAllMocks();
    messages = [];
    nextId = 1;
    quickReplyCalls = [];
    chatBodies = [];
    quickReplyHandler = async () => json({ message_id: 2, items: ITEMS, cached: false, model: 'gemini-3.5-flash-lite' });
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
        return json([{ id: 1, title: '快捷欄', is_pinned: false, updated_at: '2026-11-30T09:00:00Z' }]);
      }
      if (url === '/api/conversations/1/messages') return json(messages);
      if (url === '/api/keys') return json([{ id: 7, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free' }]);
      if (url === '/api/conversations/1/chat' && method === 'POST') {
        const body = JSON.parse(String(init?.body));
        chatBodies.push(body);
        const userId = nextId++;
        const asstId = nextId++;
        messages = [
          ...messages,
          { id: userId, conversation_id: 1, role: 'user', status: 'completed', content_blocks: body.content_blocks, created_at: '2026-11-30T10:00:00Z' },
          { id: asstId, conversation_id: 1, role: 'assistant', status: 'completed', content_blocks: [{ type: 'text', text: '回答內容' }], metadata: null, created_at: '2026-11-30T10:00:01Z' },
        ];
        return new Response(
          sse([
            { event: 'meta', data: { user_message_id: userId, assistant_message_id: asstId } },
            { event: 'delta', data: { text: '回答內容' } },
            { event: 'usage', data: { input_tokens: 10, output_tokens: 4, is_estimated: false } },
            { event: 'done', data: { status: 'completed' } },
          ]),
          { status: 200, headers: { 'Content-Type': 'text/event-stream' } }
        );
      }
      if (/\/api\/conversations\/1\/messages\/\d+\/quick-replies$/.test(url) && method === 'POST') {
        quickReplyCalls.push({ url, body: JSON.parse(String(init?.body)), signal: init?.signal });
        return quickReplyHandler(url, init);
      }
      return json({});
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  async function send(wrapper: ReturnType<typeof mount>, text: string) {
    await wrapper.find('textarea').setValue(text);
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();
    await flushPromises();
  }

  it('回覆完成後請模型建議下一步；點按鈕把內容放進輸入框，不直接送出', async () => {
    const wrapper = mount(ChatView);
    await flushPromises();
    await send(wrapper, '介紹 Python');

    expect(quickReplyCalls).toHaveLength(1);
    expect(quickReplyCalls[0].url).toBe('/api/conversations/1/messages/2/quick-replies');
    expect(quickReplyCalls[0].body).toEqual({ model: 'gemini-3.5-flash-lite', api_key_id: 7 });

    const buttons = wrapper.findAll('[data-testid="quick-reply-btn"]');
    expect(buttons.map((b) => b.text())).toEqual(['舉個例子', '整理重點']);

    await buttons[1].trigger('click');
    expect((wrapper.find('textarea').element as HTMLTextAreaElement).value).toBe('請把剛才的回答整理成三點重點。');
    expect(chatBodies).toHaveLength(1);
  });

  it('關閉開關後不呼叫、不顯示，並記住設定', async () => {
    const wrapper = mount(ChatView);
    await flushPromises();
    const toggle = wrapper.find('[data-testid="quick-reply-toggle"]');
    expect(toggle.attributes('aria-pressed')).toBe('true');
    await toggle.trigger('click');
    expect(store.ai_platform_quick_replies).toBe('0');
    expect(toggle.attributes('aria-pressed')).toBe('false');

    await send(wrapper, '介紹 Python');
    expect(chatBodies).toHaveLength(1);
    expect(quickReplyCalls).toHaveLength(0);
    expect(wrapper.find('[data-testid="quick-reply-bar"]').exists()).toBe(false);

    // 重新開啟頁面仍是關閉
    const again = mount(ChatView);
    await flushPromises();
    expect(again.find('[data-testid="quick-reply-toggle"]').attributes('aria-pressed')).toBe('false');
  });

  it('歷史回覆已有建議時直接顯示，不再呼叫模型', async () => {
    messages = [
      { id: 11, conversation_id: 1, role: 'user', status: 'completed', content_blocks: [{ type: 'text', text: '問題' }], created_at: '2026-11-30T09:00:00Z' },
      {
        id: 12,
        conversation_id: 1,
        role: 'assistant',
        status: 'completed',
        content_blocks: [{ type: 'text', text: '舊回答' }],
        metadata: { quick_replies: { items: [{ label: '繼續', prompt: '請繼續' }], model: 'gemini-3.5-flash-lite' } },
        created_at: '2026-11-30T09:00:01Z',
      },
    ];
    const wrapper = mount(ChatView);
    await flushPromises();
    expect(wrapper.findAll('[data-testid="quick-reply-btn"]').map((b) => b.text())).toEqual(['繼續']);
    expect(quickReplyCalls).toHaveLength(0);
  });

  it('建議失敗只在快捷欄顯示一行，回答與錯誤橫幅不受影響', async () => {
    quickReplyHandler = async () =>
      json({ detail: { error: { code: 'RATE_LIMITED', http_status: 429, message: '已達速率上限，請稍後再試' } } }, 429);
    const wrapper = mount(ChatView);
    await flushPromises();
    await send(wrapper, '介紹 Python');

    expect(quickReplyCalls).toHaveLength(1);
    const err = wrapper.find('[data-testid="quick-reply-error"]');
    expect(err.exists()).toBe(true);
    expect(err.text()).toContain('沒有產生建議');
    expect(wrapper.text()).toContain('回答內容');
    expect(wrapper.findAll('[data-testid="quick-reply-btn"]')).toHaveLength(0);
  });

  it('送出新訊息時中止還在產生的建議', async () => {
    quickReplyHandler = (_url, init) =>
      new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
      });
    const wrapper = mount(ChatView);
    await flushPromises();
    await send(wrapper, '第一題');

    expect(quickReplyCalls).toHaveLength(1);
    expect(wrapper.find('[data-testid="quick-reply-loading"]').exists()).toBe(true);
    const firstSignal = quickReplyCalls[0].signal!;
    expect(firstSignal.aborted).toBe(false);

    await send(wrapper, '第二題');
    expect(firstSignal.aborted).toBe(true);
    expect(chatBodies).toHaveLength(2);
    // 第二則回覆完成後重新請求（針對新的回覆）
    expect(quickReplyCalls).toHaveLength(2);
    expect(quickReplyCalls[1].url).toBe('/api/conversations/1/messages/4/quick-replies');
    expect(wrapper.find('[data-testid="quick-reply-error"]').exists()).toBe(false);
  });
});
