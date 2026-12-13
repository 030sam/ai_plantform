import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ChatView from '../ChatView.vue';

/**
 * T-75-F（D-075）：送出前金鑰與模型要是同一家供應商
 * - 有同供應商的金鑰：自動換過去再送（用量記在對的金鑰）
 * - 沒有：不送出，顯示要新增哪家金鑰
 * - 自架端點不檢查
 */
describe('ChatView.vue 金鑰與模型供應商一致（D-075）', () => {
  let store: Record<string, string> = {};
  let chatBodies: any[] = [];
  let keyList: Array<Record<string, unknown>> = [];

  const json = (data: unknown, status = 200) =>
    new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

  function setupStore(model: string, keyId: string, baseUrl = '') {
    store = {
      ai_platform_selected_model: model,
      ai_platform_selected_key_id: keyId,
      ai_platform_quick_replies: '0',
      ...(baseUrl ? { ai_platform_custom_base_url: baseUrl } : {}),
    };
  }

  beforeEach(() => {
    vi.restoreAllMocks();
    chatBodies = [];
    sessionStorage.clear();
    setupStore('gemini-3.5-flash-lite', '7');
    keyList = [{ id: 7, alias: 'Gemini 金鑰', provider: 'gemini', billing_mode: 'free' }];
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
        return json({ supports_thinking: false, can_disable: true, source: 'unknown', custom_endpoint: false });
      }
      if (url === '/api/conversations' && method === 'GET') {
        return json([{ id: 1, title: '測試', is_pinned: false, updated_at: '2026-12-13T09:00:00Z' }]);
      }
      if (url === '/api/conversations/1/messages') return json([]);
      if (url === '/api/keys') return json(keyList);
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

  async function send(wrapper: ReturnType<typeof mount>) {
    await wrapper.find('textarea').setValue('你好');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();
  }

  it('選了 Claude 模型但目前是 Gemini 金鑰：自動改用 Anthropic 金鑰送出', async () => {
    keyList = [
      { id: 7, alias: 'Gemini 金鑰', provider: 'gemini', billing_mode: 'free' },
      { id: 8, alias: 'Claude 金鑰', provider: 'anthropic', billing_mode: 'free' },
    ];
    setupStore('claude-sonnet-5-5', '7');
    const wrapper = mount(ChatView);
    await flushPromises();
    await send(wrapper);
    expect(chatBodies).toHaveLength(1);
    expect(chatBodies[0].model).toBe('claude-sonnet-5-5');
    expect(chatBodies[0].api_key_id).toBe(8);
    expect(store.ai_platform_selected_key_id).toBe('8');
  });

  it('沒有 Anthropic 金鑰：不送出，提示到金鑰管理新增', async () => {
    setupStore('claude-sonnet-5-5', '7');
    const wrapper = mount(ChatView);
    await flushPromises();
    await send(wrapper);
    expect(chatBodies).toHaveLength(0);
    expect(wrapper.text()).toContain('不能用「claude-sonnet-5-5」');
    expect(wrapper.text()).toContain('新增 Anthropic 金鑰');
  });

  it('同供應商照常送出、金鑰不變', async () => {
    const wrapper = mount(ChatView);
    await flushPromises();
    await send(wrapper);
    expect(chatBodies).toHaveLength(1);
    expect(chatBodies[0].api_key_id).toBe(7);
  });

  it('自架端點不檢查供應商', async () => {
    setupStore('qwen2.5:14b', '7', 'http://127.0.0.1:1235/v1');
    const wrapper = mount(ChatView);
    await flushPromises();
    await send(wrapper);
    expect(chatBodies).toHaveLength(1);
    expect(chatBodies[0].base_url).toBe('http://127.0.0.1:1235/v1');
  });
});
