import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ChatView from '../ChatView.vue';
import StreamingMessage from '../../components/StreamingMessage.vue';

/**
 * T-52-F（D-052）／T-59-F（D-059）：顯示模型思考過程、所有模型的思考開關
 * - 換模型時向後端查能不能思考（GET /api/thinking-models/check），能才出現「思考」開關（預設開，記在這台瀏覽器）；
 *   開啟時送出帶 thinking: true，關閉時不帶
 * - 查不到能力（不支援）的模型不出現開關；固定會思考的模型顯示「思考：固定開」且不能按
 * - 串流中：只有思考內容時展開顯示「思考中…」；正式回答開始後自動收起，點一下可再展開
 * - 完成後：歷史訊息的思考過程預設收起，點開才看到內容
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

const REASONING = '先想一想：使用者想知道答案。';

describe('StreamingMessage.vue 思考過程（D-052）', () => {
  it('還沒開始回答時展開；開始回答後自動收起，點一下可再展開', async () => {
    const wrapper = mount(StreamingMessage, {
      props: { text: '', modelName: 'google/gemma-4-e2b', reasoning: REASONING },
    });
    const panel = wrapper.find('[data-testid="reasoning-panel"]');
    expect(panel.exists()).toBe(true);
    expect(panel.text()).toContain('思考中');
    expect(wrapper.find('[data-testid="reasoning-body"]').text()).toContain(REASONING);
    expect(wrapper.find('.message-body').exists()).toBe(false);
    expect(wrapper.find('.status-tag').text()).toContain('思考中');

    await wrapper.setProps({ text: '答案是 42。' });
    expect(wrapper.find('[data-testid="reasoning-body"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="reasoning-toggle"]').text()).toContain('思考過程');
    expect(wrapper.find('.message-body').text()).toContain('答案是 42。');

    await wrapper.find('[data-testid="reasoning-toggle"]').trigger('click');
    expect(wrapper.find('[data-testid="reasoning-body"]').text()).toContain(REASONING);
  });

  it('沒有思考內容時不顯示思考區', () => {
    const wrapper = mount(StreamingMessage, { props: { text: '你好', modelName: 'm', reasoning: '' } });
    expect(wrapper.find('[data-testid="reasoning-panel"]').exists()).toBe(false);
    expect(wrapper.find('.message-body').text()).toContain('你好');
  });
});

describe('ChatView.vue 思考開關（D-052／D-059）', () => {
  let store: Record<string, string> = {};
  let messages: Msg[] = [];
  let chatBodies: any[] = [];
  let checkCalls: URLSearchParams[] = [];

  /** 模擬後端判斷結果（後端只讀已知能力資訊，不發訊息測試） */
  const SUPPORT: Record<string, { supports_thinking: boolean; can_disable: boolean; source: string; custom_endpoint: boolean }> = {
    'google/gemma-4-e2b': { supports_thinking: true, can_disable: true, source: 'name_rule', custom_endpoint: true },
    'gemini-2.5-flash': { supports_thinking: true, can_disable: true, source: 'litellm', custom_endpoint: false },
    'claude-sonnet-5-5': { supports_thinking: true, can_disable: false, source: 'litellm', custom_endpoint: false },
    'gemini-2.0-flash': { supports_thinking: false, can_disable: true, source: 'litellm', custom_endpoint: false },
  };

  const json = (data: unknown, status = 200) =>
    new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

  function successChat(body: any): Response {
    messages = [
      {
        id: 1,
        conversation_id: 1,
        role: 'user',
        status: 'completed',
        content_blocks: body.content_blocks,
        metadata: null,
        created_at: '2026-12-05T10:00:00Z',
      },
      {
        id: 2,
        conversation_id: 1,
        role: 'assistant',
        status: 'completed',
        model: body.model,
        content_blocks: [{ type: 'text', text: '答案是 42。' }],
        metadata: body.thinking ? { reasoning: { text: REASONING, chars: 14, truncated: false, duration_ms: 2100 } } : null,
        created_at: '2026-12-05T10:00:03Z',
      },
    ];
    return new Response(
      sse([
        { event: 'meta', data: { user_message_id: 1, assistant_message_id: 2 } },
        ...(body.thinking ? [{ event: 'reasoning', data: { text: '先想一想：' } }, { event: 'reasoning', data: { text: '使用者想知道答案。' } }] : []),
        { event: 'delta', data: { text: '答案是 42。' } },
        { event: 'usage', data: { input_tokens: 30, output_tokens: 20, is_estimated: false } },
        { event: 'done', data: { status: 'completed' } },
      ]),
      { status: 200, headers: { 'Content-Type': 'text/event-stream' } }
    );
  }

  function setupStore(model: string, baseUrl = '') {
    store = {
      ai_platform_selected_model: model,
      ai_platform_selected_key_id: '7',
      ai_platform_quick_replies: '0',
      ...(baseUrl ? { ai_platform_custom_base_url: baseUrl } : {}),
    };
  }

  async function send(wrapper: any, text = '請問答案') {
    await wrapper.find('textarea').setValue(text);
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();
    await flushPromises();
  }

  beforeEach(() => {
    vi.restoreAllMocks();
    messages = [];
    chatBodies = [];
    checkCalls = [];
    setupStore('google/gemma-4-e2b', 'http://127.0.0.1:1234/v1');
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
      if (url.startsWith('/api/thinking-models/check?')) {
        const params = new URLSearchParams(url.split('?')[1]);
        checkCalls.push(params);
        const model = params.get('model') || '';
        const info = SUPPORT[model] ?? { supports_thinking: false, can_disable: true, source: 'unknown', custom_endpoint: false };
        return json({ model, ...info });
      }
      if (url === '/api/conversations' && method === 'GET') {
        return json([{ id: 1, title: '思考', is_pinned: false, updated_at: '2026-12-05T09:00:00Z' }]);
      }
      if (url === '/api/conversations/1/messages') return json(messages);
      if (url === '/api/keys') {
        return json([{ id: 7, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free' }]);
      }
      if (url === '/api/conversations/1/chat' && method === 'POST') {
        const body = JSON.parse(String(init?.body));
        chatBodies.push(body);
        return successChat(body);
      }
      if (/quick-replies$/.test(url)) return json({ items: [] });
      return json({});
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('自架 Gemma 4：查詢能力後顯示開關，預設開啟、送出帶 thinking；完成後思考過程收起、點開可看', async () => {
    const wrapper = mount(ChatView);
    await flushPromises();

    // 查詢帶目前模型與自架網址（雲端金鑰不送到自架網址）
    const last = checkCalls[checkCalls.length - 1];
    expect(last.get('model')).toBe('google/gemma-4-e2b');
    expect(last.get('base_url')).toBe('http://127.0.0.1:1234/v1');
    expect(last.get('api_key_id')).toBeNull();

    const toggle = wrapper.find('[data-testid="thinking-toggle"]');
    expect(toggle.exists()).toBe(true);
    expect(toggle.text()).toContain('思考：開');

    await send(wrapper);
    expect(chatBodies).toHaveLength(1);
    expect(chatBodies[0].thinking).toBe(true);
    expect(chatBodies[0].model).toBe('google/gemma-4-e2b');

    const panel = wrapper.find('[data-testid="reasoning-panel"]');
    expect(panel.exists()).toBe(true);
    expect(panel.text()).toContain('思考過程（約 2 秒）');
    expect(wrapper.find('[data-testid="reasoning-body"]').exists()).toBe(false);
    expect(wrapper.text()).toContain('答案是 42。');

    await wrapper.find('[data-testid="reasoning-toggle"]').trigger('click');
    expect(wrapper.find('[data-testid="reasoning-body"]').text()).toContain(REASONING);
  });

  it('關閉思考後不帶 thinking，並記在這台瀏覽器', async () => {
    const wrapper = mount(ChatView);
    await flushPromises();
    await wrapper.find('[data-testid="thinking-toggle"]').trigger('click');
    expect(wrapper.find('[data-testid="thinking-toggle"]').text()).toContain('思考：關');
    expect(store.ai_platform_thinking).toBe('0');

    await send(wrapper);
    expect(chatBodies).toHaveLength(1);
    expect(chatBodies[0].thinking).toBeUndefined();
    expect(wrapper.find('[data-testid="reasoning-panel"]').exists()).toBe(false);
  });

  it('雲端模型（Gemini 2.5 Flash）也能用：顯示開關，查詢帶金鑰 id', async () => {
    setupStore('gemini-2.5-flash');
    const wrapper = mount(ChatView);
    await flushPromises();
    const last = checkCalls[checkCalls.length - 1];
    expect(last.get('model')).toBe('gemini-2.5-flash');
    expect(last.get('api_key_id')).toBe('7');
    expect(last.get('base_url')).toBeNull();

    const toggle = wrapper.find('[data-testid="thinking-toggle"]');
    expect(toggle.exists()).toBe(true);
    expect(toggle.text()).toContain('思考：開');
    await send(wrapper);
    expect(chatBodies[0].thinking).toBe(true);
  });

  it('不能思考的模型不顯示開關', async () => {
    setupStore('gemini-2.0-flash');
    const wrapper = mount(ChatView);
    await flushPromises();
    expect(checkCalls.some((p) => p.get('model') === 'gemini-2.0-flash')).toBe(true);
    expect(wrapper.find('[data-testid="thinking-toggle"]').exists()).toBe(false);
  });

  it('查詢失敗時當作不支援，不顯示開關也不跳錯誤', async () => {
    setupStore('gemini-2.5-flash');
    const original = (globalThis.fetch as any).getMockImplementation();
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).startsWith('/api/thinking-models/check?')) return json({ detail: 'boom' }, 500);
      return original(input, init);
    });
    const wrapper = mount(ChatView);
    await flushPromises();
    expect(wrapper.find('[data-testid="thinking-toggle"]').exists()).toBe(false);
  });

  it('固定會思考的模型：顯示「思考：固定開」，按了也不會改設定', async () => {
    setupStore('claude-sonnet-5-5');
    store.ai_platform_thinking = '0';
    const wrapper = mount(ChatView);
    await flushPromises();
    const toggle = wrapper.find('[data-testid="thinking-toggle"]');
    expect(toggle.exists()).toBe(true);
    expect(toggle.text()).toContain('思考：固定開');
    expect(toggle.attributes('disabled')).toBeDefined();
    expect(toggle.attributes('aria-pressed')).toBe('true');
    await toggle.trigger('click');
    expect(store.ai_platform_thinking).toBe('0');
  });
});
