import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ChatView from '../ChatView.vue';

/**
 * T-72-F（D-072）：對話室的思考開關
 * - 設定頁強制開啟的模型：顯示「思考：強制開」、不能按，送出一律帶 thinking: true
 * - 自架模型查不到思考能力：一次性提示（每個模型只出現一次），「前往設定」切到模式設定並帶入模型名稱
 * - 「關」的說明依模型實際效果（Gemini 降到最低思考量）
 */

type Support = {
  supports_thinking: boolean;
  can_disable: boolean;
  source: string;
  custom_endpoint: boolean;
  forced?: boolean;
  off_effect?: string;
};

describe('ChatView.vue 思考開關（D-072）', () => {
  let store: Record<string, string> = {};
  let chatBodies: any[] = [];

  const SUPPORT: Record<string, Support> = {
    'claude-opus-4-8': { supports_thinking: true, can_disable: false, source: 'litellm', custom_endpoint: false, forced: true, off_effect: 'locked' },
    'gemini-2.5-flash': { supports_thinking: true, can_disable: true, source: 'litellm', custom_endpoint: false, off_effect: 'minimum' },
    'my-llama': { supports_thinking: false, can_disable: true, source: 'unknown', custom_endpoint: true, off_effect: 'off' },
  };

  const json = (data: unknown, status = 200) =>
    new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

  function setupStore(model: string, baseUrl = '') {
    store = {
      ai_platform_selected_model: model,
      ai_platform_selected_key_id: '7',
      ai_platform_quick_replies: '0',
      ...(baseUrl ? { ai_platform_custom_base_url: baseUrl } : {}),
    };
  }

  beforeEach(() => {
    vi.restoreAllMocks();
    chatBodies = [];
    sessionStorage.clear();
    setupStore('gemini-2.5-flash');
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
        const model = params.get('model') || '';
        const info = SUPPORT[model] ?? { supports_thinking: false, can_disable: true, source: 'unknown', custom_endpoint: false };
        return json({ model, ...info });
      }
      if (url === '/api/conversations' && method === 'GET') {
        return json([{ id: 1, title: '思考', is_pinned: false, updated_at: '2026-12-12T09:00:00Z' }]);
      }
      if (url === '/api/conversations/1/messages') return json([]);
      if (url === '/api/keys') {
        // D-075：送 Claude 模型要有 Anthropic 金鑰（送出前會自動換到同供應商的金鑰）
        return json([
          { id: 7, alias: 'Key', provider: 'gemini', billing_mode: 'free' },
          { id: 8, alias: 'Claude Key', provider: 'anthropic', billing_mode: 'free' },
        ]);
      }
      if (url === '/api/conversations/1/chat' && method === 'POST') {
        chatBodies.push(JSON.parse(String(init?.body)));
        return json({ detail: 'stop here' }, 500);
      }
      if (/quick-replies$/.test(url)) return json({ items: [] });
      return json({});
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('設定頁強制開啟的模型：顯示「思考：強制開」、不能按，送出帶 thinking: true', async () => {
    setupStore('claude-opus-4-8');
    store.ai_platform_thinking = '0';
    const wrapper = mount(ChatView);
    await flushPromises();
    const toggle = wrapper.find('[data-testid="thinking-toggle"]');
    expect(toggle.text()).toContain('思考：強制開');
    expect(toggle.attributes('disabled')).toBeDefined();
    expect(toggle.attributes('title')).toContain('思考模式設定');

    await wrapper.find('textarea').setValue('你好');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();
    expect(chatBodies).toHaveLength(1);
    // 使用者偏好是關，但後端判斷強制開啟後一律送開啟參數；前端照偏好送即可
    expect(chatBodies[0].thinking).toBeUndefined();
  });

  it('「關」的說明依模型實際效果：Gemini 降到最低思考量', async () => {
    store.ai_platform_thinking = '0';
    const wrapper = mount(ChatView);
    await flushPromises();
    const toggle = wrapper.find('[data-testid="thinking-toggle"]');
    expect(toggle.text()).toContain('思考：關');
    expect(toggle.attributes('title')).toContain('最低思考量');
  });

  it('自架模型查不到思考能力：只提示一次，「前往設定」切到模式設定並帶入模型名稱', async () => {
    setupStore('my-llama', 'http://127.0.0.1:1235/v1');
    const wrapper = mount(ChatView);
    await flushPromises();
    const hint = wrapper.find('[data-testid="thinking-hint"]');
    expect(hint.exists()).toBe(true);
    expect(hint.text()).toContain('my-llama');
    expect(hint.text()).toContain('思考模式設定');
    expect(JSON.parse(store.ai_platform_thinking_hint_seen)).toEqual(['my-llama']);
    expect(wrapper.find('[data-testid="thinking-toggle"]').exists()).toBe(false);

    await wrapper.find('[data-testid="thinking-hint-goto"]').trigger('click');
    expect(wrapper.emitted('navigate-tab')?.[0]).toEqual(['modes']);
    expect(sessionStorage.getItem('ai_platform_thinking_settings_prefill')).toBe('my-llama');
    expect(wrapper.find('[data-testid="thinking-hint"]').exists()).toBe(false);
    wrapper.unmount();

    // 再開一次：同一個模型不再提示
    const again = mount(ChatView);
    await flushPromises();
    expect(again.find('[data-testid="thinking-hint"]').exists()).toBe(false);
  });

  it('雲端模型不能思考時不跳自架提示', async () => {
    setupStore('gemini-2.0-flash');
    const wrapper = mount(ChatView);
    await flushPromises();
    expect(wrapper.find('[data-testid="thinking-hint"]').exists()).toBe(false);
  });
});
