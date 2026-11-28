import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ChatView from '../ChatView.vue';

/**
 * P-15：前端送出的 api_key_id / base_url 必須配合後端 P-06 防呆
 * （已選擇儲存的金鑰時，不得以不同網址覆蓋金鑰本身的端點）。
 */

type KeyItem = { id: number; alias: string; provider: string; billing_mode: string; base_url?: string | null };

function createFetchHandler(keys: KeyItem[], onChat: (body: any) => void) {
  const encoder = new TextEncoder();
  return async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = String(input);
    const method = (init?.method || 'GET').toUpperCase();

    if (url === '/api/conversations' && method === 'GET') {
      return new Response(
        JSON.stringify([{ id: 1, title: '端點測試', is_pinned: false, updated_at: '2026-11-28T10:00:00Z' }]),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    if (url === '/api/conversations/1/messages' && method === 'GET') {
      return new Response(JSON.stringify([]), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }
    if (url === '/api/keys' && method === 'GET') {
      return new Response(JSON.stringify(keys), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }
    if (url === '/api/conversations/1/chat' && method === 'POST') {
      onChat(JSON.parse(String(init?.body || '{}')));
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          controller.enqueue(
            encoder.encode(
              'event: meta\ndata: {"user_message_id":1,"assistant_message_id":2}\n\n' +
                'event: delta\ndata: {"text":"ok"}\n\n' +
                'event: done\ndata: {"status":"completed"}\n\n'
            )
          );
          controller.close();
        },
      });
      return new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
    }
    return new Response('{}', { status: 200 });
  };
}

describe('ChatView.vue 金鑰與自架端點網址的送出規則 (P-15)', () => {
  let store: Record<string, string> = {};

  function setupStorage(initial: Record<string, string>) {
    store = { ...initial };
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
    if (!HTMLElement.prototype.scrollIntoView) {
      HTMLElement.prototype.scrollIntoView = vi.fn();
    }
  });

  afterEach(() => {
    store = {};
    vi.restoreAllMocks();
  });

  it('選了已綁定 base_url 的自架金鑰時，只送金鑰 ID，不送輸入框殘留的不同網址', async () => {
    setupStorage({
      ai_platform_selected_model: 'qwen2.5:14b',
      ai_platform_selected_key_id: '5',
      ai_platform_custom_base_url: 'http://127.0.0.1:9999/v1',
    });
    let chatBody: any = null;
    vi.spyOn(globalThis, 'fetch').mockImplementation(
      createFetchHandler(
        [{ id: 5, alias: 'LM Studio', provider: 'openai', billing_mode: 'free', base_url: 'http://127.0.0.1:1234/v1' }],
        (body) => {
          chatBody = body;
        }
      )
    );

    const wrapper = mount(ChatView);
    await flushPromises();
    await wrapper.find('textarea').setValue('你好');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();

    expect(chatBody).not.toBeNull();
    expect(chatBody.api_key_id).toBe(5);
    expect(chatBody.base_url).toBeUndefined();
  });

  it('雲端金鑰且沒有自架網址時，送出金鑰 ID 且不帶 base_url', async () => {
    setupStorage({
      ai_platform_selected_model: 'gemini-3.5-flash-lite',
      ai_platform_selected_key_id: '3',
    });
    let chatBody: any = null;
    vi.spyOn(globalThis, 'fetch').mockImplementation(
      createFetchHandler(
        [{ id: 3, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free', base_url: null }],
        (body) => {
          chatBody = body;
        }
      )
    );

    const wrapper = mount(ChatView);
    await flushPromises();
    await wrapper.find('textarea').setValue('你好');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();

    expect(chatBody).not.toBeNull();
    expect(chatBody.api_key_id).toBe(3);
    expect(chatBody.base_url).toBeUndefined();
  });
});
