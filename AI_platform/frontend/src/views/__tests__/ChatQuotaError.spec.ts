import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ChatView from '../ChatView.vue';

function createBaseFetchHandler(chatHandler: () => Promise<Response>) {
  return async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = String(input);
    const method = (init?.method || 'GET').toUpperCase();

    if (url === '/api/conversations' && method === 'GET') {
      return new Response(
        JSON.stringify([{ id: 1, title: '測試對話', is_pinned: false, updated_at: '2026-11-26T10:00:00Z' }]),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    if (url === '/api/conversations/1/messages' && method === 'GET') {
      return new Response(JSON.stringify([]), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }
    if (url === '/api/keys' && method === 'GET') {
      return new Response(
        JSON.stringify([
          {
            id: 7,
            alias: 'Anthropic Paid',
            provider: 'anthropic',
            billing_mode: 'paid',
          },
        ]),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    if (url === '/api/conversations/1/chat' && method === 'POST') {
      return chatHandler();
    }
    return new Response('{}', { status: 200 });
  };
}

describe('ChatView.vue HTTP 403 額度阻擋與軟上限警告顯示 (F-09 / P1-25)', () => {
  let store: Record<string, string> = {};

  beforeEach(() => {
    vi.restoreAllMocks();
    store = {
      ai_platform_selected_model: 'claude-sonnet-5-5',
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
  });

  afterEach(() => {
    store = {};
    vi.restoreAllMocks();
  });

  it('收到 HTTP 403 QUOTA_HARD_LIMIT 時顯示明顯錯誤提示橫幅', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(
      createBaseFetchHandler(async () =>
        new Response(
          JSON.stringify({
            detail: {
              error: {
                code: 'QUOTA_HARD_LIMIT',
                http_status: 403,
                message: '已達當月費用硬上限（$5.0000 / $5.0000 USD），系統已拒絕送出請求',
              },
            },
          }),
          { status: 403, headers: { 'Content-Type': 'application/json' } }
        )
      )
    );

    const wrapper = mount(ChatView);
    await flushPromises();

    await wrapper.find('textarea').setValue('你好');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();

    const alertBanner = wrapper.find('.error-banner[role="alert"]');
    expect(alertBanner.exists()).toBe(true);
    expect(alertBanner.text()).toContain('QUOTA_HARD_LIMIT');
    expect(alertBanner.text()).toContain('已達當月費用硬上限');
  });

  it('收到 HTTP 403 PRICE_UNKNOWN 時顯示未知單價防呆錯誤提示', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(
      createBaseFetchHandler(async () =>
        new Response(
          JSON.stringify({
            detail: {
              error: {
                code: 'PRICE_UNKNOWN',
                http_status: 403,
                message: '無法確認金額上限，請先設定模型單價（claude-sonnet-5-5）',
              },
            },
          }),
          { status: 403, headers: { 'Content-Type': 'application/json' } }
        )
      )
    );

    const wrapper = mount(ChatView);
    await flushPromises();

    await wrapper.find('textarea').setValue('你好');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();

    const alertBanner = wrapper.find('.error-banner[role="alert"]');
    expect(alertBanner.exists()).toBe(true);
    expect(alertBanner.text()).toContain('PRICE_UNKNOWN');
    expect(alertBanner.text()).toContain('無法確認金額上限');
    const gotoBtn = wrapper.find('[data-testid="goto-pricing-btn"]');
    expect(gotoBtn.exists()).toBe(true);
    await gotoBtn.trigger('click');
    expect(wrapper.emitted('navigate-tab')).toEqual([['keys']]);
  });

  it('收到 SSE QUOTA_SOFT_LIMIT warning 事件時顯示軟上限警告橫幅', async () => {
    const encoder = new TextEncoder();
    const ssePayload =
      'event: meta\ndata: {"user_message_id":1,"assistant_message_id":2}\n\n' +
      'event: warning\ndata: {"code":"QUOTA_SOFT_LIMIT","message":"⚠️ 已達當月費用軟上限"}\n\n' +
      'event: delta\ndata: {"text":"回覆內容"}\n\n' +
      'event: done\ndata: {"status":"completed"}\n\n';

    vi.spyOn(globalThis, 'fetch').mockImplementation(
      createBaseFetchHandler(async () => {
        const stream = new ReadableStream({
          start(controller) {
            controller.enqueue(encoder.encode(ssePayload));
            controller.close();
          },
        });
        return new Response(stream, {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        });
      })
    );

    const wrapper = mount(ChatView);
    await flushPromises();

    await wrapper.find('textarea').setValue('你好');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();

    const warnBanner = wrapper.find('.warning-banner[role="status"]');
    expect(warnBanner.exists()).toBe(true);
    expect(warnBanner.text()).toContain('已達當月費用軟上限');
  });
});
