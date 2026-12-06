import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ChatView from '../ChatView.vue';
import MessageHistory, { type ChatMessage } from '../../components/MessageHistory.vue';

/**
 * T-T-03（D-051）：快捷欄位置與生成耗時
 * - 快捷欄固定放在最新回答下方，不放在輸入框上方，也沒有切換按鈕
 * - 「重新生成」放在快捷欄；同一題有多份回答時，其他份的卡片仍有自己的重新生成
 * - 回答旁顯示生成耗時；舊訊息沒有記錄時不顯示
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

describe('ChatView.vue 快捷欄位置與生成耗時（D-051）', () => {
  let store: Record<string, string> = {};
  let messages: Msg[] = [];

  const json = (data: unknown, status = 200) =>
    new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

  function setup(initialStore: Record<string, string> = {}) {
    store = {
      ai_platform_selected_model: 'gemini-3.5-flash-lite',
      ai_platform_selected_key_id: '7',
      ...initialStore,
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
  }

  beforeEach(() => {
    vi.restoreAllMocks();
    messages = [];
    if (!HTMLElement.prototype.scrollIntoView) {
      HTMLElement.prototype.scrollIntoView = vi.fn();
    }
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      if (url === '/api/conversations' && method === 'GET') {
        return json([{ id: 1, title: '快捷欄位置', is_pinned: false, updated_at: '2026-12-05T09:00:00Z' }]);
      }
      if (url === '/api/conversations/1/messages') return json(messages);
      if (url === '/api/keys') return json([{ id: 7, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free' }]);
      if (url === '/api/conversations/1/chat' && method === 'POST') {
        const body = JSON.parse(String(init?.body));
        messages = [
          { id: 1, conversation_id: 1, role: 'user', status: 'completed', content_blocks: body.content_blocks, created_at: '2026-12-05T10:00:00Z' },
          {
            id: 2,
            conversation_id: 1,
            role: 'assistant',
            status: 'completed',
            content_blocks: [{ type: 'text', text: '回答內容' }],
            usage: { input_tokens: 10, output_tokens: 4, is_estimated: false, duration_ms: 12345 },
            metadata: null,
            created_at: '2026-12-05T10:00:01Z',
          },
        ];
        return new Response(
          sse([
            { event: 'meta', data: { user_message_id: 1, assistant_message_id: 2 } },
            { event: 'delta', data: { text: '回答內容' } },
            { event: 'usage', data: { input_tokens: 10, output_tokens: 4, is_estimated: false, duration_ms: 12345 } },
            { event: 'done', data: { status: 'completed' } },
          ]),
          { status: 200, headers: { 'Content-Type': 'text/event-stream' } }
        );
      }
      if (/\/api\/conversations\/1\/messages\/\d+\/quick-replies$/.test(url) && method === 'POST') {
        return json({ message_id: 2, items: ITEMS, cached: false, model: 'gemini-3.5-flash-lite' });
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

  it('快捷欄固定放在最新回答下方，回答旁顯示生成耗時', async () => {
    setup();
    const wrapper = mount(ChatView);
    await flushPromises();
    await send(wrapper, '介紹 Python');

    const area = wrapper.find('[data-testid="quick-action-area"]');
    expect(area.exists()).toBe(true);
    expect(area.element.closest('.chat-input-area')).toBeNull();
    expect(wrapper.find('.chat-input-area [data-testid="quick-action-bar"]').exists()).toBe(false);
    expect(area.findAll('[data-testid="quick-reply-btn"]').map((b) => b.text())).toEqual(['舉個例子', '整理重點']);
    expect(area.find('[data-testid="rerun-open-btn"]').exists()).toBe(true);
    expect(area.find('[data-testid="regenerate-btn"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="answer-card"] [data-testid="regenerate-btn"]').exists()).toBe(false);

    // 點按鈕一樣把提示詞放進輸入框
    await area.findAll('[data-testid="quick-reply-btn"]')[0].trigger('click');
    expect((wrapper.find('textarea').element as HTMLTextAreaElement).value).toBe('請針對剛才的回答舉一個具體例子。');

    expect(wrapper.find('[data-testid="message-duration"]').text()).toContain('生成 12.3 秒');
    // 不再提供位置切換按鈕
    expect(wrapper.find('[data-testid="quick-reply-position-toggle"]').exists()).toBe(false);
  });

  it('重新開啟頁面時，歷史回答的建議也顯示在回答下方', async () => {
    setup();
    messages = [
      { id: 11, conversation_id: 1, role: 'user', status: 'completed', content_blocks: [{ type: 'text', text: '問題' }], created_at: '2026-12-05T09:00:00Z' },
      {
        id: 12,
        conversation_id: 1,
        role: 'assistant',
        status: 'completed',
        content_blocks: [{ type: 'text', text: '舊回答' }],
        metadata: { quick_replies: { items: [{ label: '繼續', prompt: '請繼續' }], model: 'gemini-3.5-flash-lite' } },
        created_at: '2026-12-05T09:00:01Z',
      },
    ];
    const wrapper = mount(ChatView);
    await flushPromises();
    const area = wrapper.find('[data-testid="quick-action-area"]');
    expect(area.exists()).toBe(true);
    expect(area.element.closest('.chat-input-area')).toBeNull();
    expect(area.findAll('[data-testid="quick-reply-btn"]').map((b) => b.text())).toEqual(['繼續']);
  });
});

describe('ChatView.vue 快捷欄的重新生成（D-051）', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    Object.defineProperty(window, 'localStorage', {
      value: {
        getItem: vi.fn((key: string) =>
          ({ ai_platform_selected_model: 'gemini-3.5-flash-lite', ai_platform_selected_key_id: '7' } as Record<string, string>)[key] ?? null
        ),
        setItem: vi.fn(),
        removeItem: vi.fn(),
        clear: vi.fn(),
      },
      writable: true,
      configurable: true,
    });
    if (!HTMLElement.prototype.scrollIntoView) {
      HTMLElement.prototype.scrollIntoView = vi.fn();
    }
  });

  it('同一題有兩份回答：快捷欄重新生成後續用的那份，另一份在自己的卡片上', async () => {
    const msgs = [
      { id: 11, conversation_id: 1, role: 'user', status: 'completed', content_blocks: [{ type: 'text', text: '問題' }], created_at: '2026-12-05T09:00:00Z' },
      {
        id: 12, conversation_id: 1, role: 'assistant', status: 'completed', model: 'gemma-4-31b',
        content_blocks: [{ type: 'text', text: '第一份' }], is_context_answer: true, created_at: '2026-12-05T09:00:01Z',
      },
      {
        id: 20, conversation_id: 1, role: 'assistant', status: 'completed', model: 'gemini-3.5-flash-lite',
        content_blocks: [{ type: 'text', text: '第二份' }], metadata: { rerun_of: 12 }, created_at: '2026-12-05T09:00:02Z',
      },
    ];
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      const json = (data: unknown) => new Response(JSON.stringify(data), { status: 200, headers: { 'Content-Type': 'application/json' } });
      if (url === '/api/conversations') return json([{ id: 1, title: '兩份回答', is_pinned: false, updated_at: '2026-12-05T09:00:00Z' }]);
      if (url === '/api/conversations/1/messages') return json(msgs);
      if (url === '/api/keys') return json([{ id: 7, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free' }]);
      return json({});
    });
    const wrapper = mount(ChatView);
    await flushPromises();

    const quickRegen = wrapper.find('[data-testid="quick-action-area"] [data-testid="regenerate-btn"]');
    expect(quickRegen.exists()).toBe(true);
    expect(quickRegen.attributes('title')).toContain('gemma-4-31b');
    const cards = wrapper.findAll('[data-testid="answer-card"]');
    expect(cards).toHaveLength(2);
    expect(cards[0].find('[data-testid="regenerate-btn"]').exists()).toBe(false);
    expect(cards[1].find('[data-testid="regenerate-btn"]').exists()).toBe(true);
  });
});

describe('MessageHistory.vue 生成耗時（D-051）', () => {
  function answer(id: number, usage: ChatMessage['usage'], status: ChatMessage['status'] = 'completed'): ChatMessage {
    return {
      id,
      conversation_id: 1,
      role: 'assistant',
      status,
      content_blocks: [{ type: 'text', text: `回答 ${id}` }],
      usage,
      created_at: '2026-12-05T10:00:00Z',
    } as ChatMessage;
  }

  it('依長短顯示秒或分秒；沒有記錄時不顯示', () => {
    const wrapper = mount(MessageHistory, {
      props: {
        messages: [
          { id: 1, conversation_id: 1, role: 'user', status: 'completed', content_blocks: [{ type: 'text', text: 'q1' }], created_at: '2026-12-05T10:00:00Z' } as ChatMessage,
          answer(2, { input_tokens: 1, output_tokens: 1, is_estimated: false, duration_ms: 800 }),
          { id: 3, conversation_id: 1, role: 'user', status: 'completed', content_blocks: [{ type: 'text', text: 'q2' }], created_at: '2026-12-05T10:00:00Z' } as ChatMessage,
          answer(4, { input_tokens: 1, output_tokens: 1, is_estimated: true, duration_ms: 75_000 }, 'aborted'),
          { id: 5, conversation_id: 1, role: 'user', status: 'completed', content_blocks: [{ type: 'text', text: 'q3' }], created_at: '2026-12-05T10:00:00Z' } as ChatMessage,
          answer(6, { input_tokens: 1, output_tokens: 1, is_estimated: false }),
        ],
      },
    });
    const badges = wrapper.findAll('[data-testid="message-duration"]').map((b) => b.text());
    expect(badges).toEqual(['生成 0.8 秒', '生成 1 分 15 秒']);
  });
});
