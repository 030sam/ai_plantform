import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ChatView from '../ChatView.vue';

/**
 * T-55-F（D-055，2026-12-06 全系統掃描的前端修正）
 * - H2：上方「模式」選單會 PATCH 對話的 mode_id；選「不使用模式」送 null
 * - H3：串流結束卻沒有收到 done 時，顯示「連線中斷，回覆可能沒有完成」
 * - H1：按「停止生成」後，若重新載入時回覆還是 streaming，會再載入幾次直到變成 aborted，
 *       快捷欄的「換模型再跑」會回來
 */

type Msg = Record<string, any>;

const FLASH = 'gemini-3.5-flash-lite';
const now = '2026-12-06T10:00:00Z';

function user(id: number, text: string): Msg {
  return { id, conversation_id: 1, role: 'user', status: 'completed', content_blocks: [{ type: 'text', text }], created_at: now };
}
function answer(id: number, text: string, status = 'completed'): Msg {
  return {
    id,
    conversation_id: 1,
    role: 'assistant',
    status,
    model: FLASH,
    api_key_id: 7,
    content_blocks: [{ type: 'text', text }],
    metadata: null,
    is_context_answer: true,
    created_at: now,
  };
}

describe('ChatView.vue 掃描修正（D-055）', () => {
  let store: Record<string, string> = {};
  let messageResponses: Msg[][] = [];
  let messageFetchCount = 0;
  let patchCalls: Array<{ url: string; body: any }> = [];
  let chatHandler: (init?: RequestInit) => Response;
  let convModeId: number | null = null;

  const json = (data: unknown, status = 200) =>
    new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

  beforeEach(() => {
    vi.restoreAllMocks();
    messageResponses = [[user(11, '問題一'), answer(12, '原本的回答')]];
    messageFetchCount = 0;
    patchCalls = [];
    convModeId = null;
    chatHandler = () => json({});
    store = {
      ai_platform_selected_model: FLASH,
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
        return json([{ id: 1, title: '掃描修正', is_pinned: false, mode_id: convModeId, updated_at: now }]);
      }
      if (url === '/api/conversations/1' && method === 'PATCH') {
        const body = JSON.parse(String(init?.body));
        patchCalls.push({ url, body });
        convModeId = body.mode_id;
        return json({ id: 1, title: '掃描修正', is_pinned: false, mode_id: body.mode_id, created_at: now, updated_at: now });
      }
      if (url === '/api/conversations/1/messages') {
        const idx = Math.min(messageFetchCount, messageResponses.length - 1);
        messageFetchCount += 1;
        return json(messageResponses[idx]);
      }
      if (url === '/api/modes') {
        return json([
          { id: 5, name: '程式助手', mode_type: 'coding', system_prompt: '你是工程師' },
          { id: 6, name: '文件摘要', mode_type: 'summary', system_prompt: '你是摘要專家' },
        ]);
      }
      if (url === '/api/keys') return json([{ id: 7, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free' }]);
      if (url === '/api/conversations/1/chat' && method === 'POST') return chatHandler(init);
      if (/\/quick-replies$/.test(url)) return json({ message_id: 0, items: [], cached: false });
      return json({});
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  async function mountReady() {
    const wrapper = mount(ChatView);
    await flushPromises();
    await flushPromises();
    return wrapper;
  }

  it('H2：模式選單會設定對話的 mode_id，選「不使用模式」送 null', async () => {
    const wrapper = await mountReady();
    const select = wrapper.find('[data-testid="conv-mode-select"]');
    expect(select.exists()).toBe(true);
    expect(select.findAll('option').map((o) => o.text())).toEqual(['不使用模式', '程式助手', '文件摘要']);
    expect((select.element as HTMLSelectElement).value).toBe('');

    await select.setValue('5');
    await flushPromises();
    expect(patchCalls).toEqual([{ url: '/api/conversations/1', body: { mode_id: 5 } }]);
    expect((wrapper.find('[data-testid="conv-mode-select"]').element as HTMLSelectElement).value).toBe('5');

    await wrapper.find('[data-testid="conv-mode-select"]').setValue('');
    await flushPromises();
    expect(patchCalls[1]).toEqual({ url: '/api/conversations/1', body: { mode_id: null } });
  });

  it('H3：串流結束卻沒有 done 時提示回覆可能不完整', async () => {
    chatHandler = () => {
      const encoder = new TextEncoder();
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          controller.enqueue(
            encoder.encode(
              'event: meta\ndata: {"user_message_id":21,"assistant_message_id":22}\n\n' +
                'event: delta\ndata: {"text":"半截"}\n\n'
            )
          );
          controller.close();
        },
      });
      messageResponses = [[user(11, '問題一'), answer(12, '原本的回答'), user(21, '新問題'), answer(22, '半截', 'failed')]];
      messageFetchCount = 0;
      return new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
    };
    const wrapper = await mountReady();
    await wrapper.find('textarea').setValue('新問題');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();
    await flushPromises();

    expect(wrapper.find('.error-banner').exists()).toBe(true);
    expect(wrapper.find('.error-banner').text()).toContain('STREAM_INTERRUPTED');
    expect(wrapper.find('.error-banner').text()).toContain('回覆可能沒有完成');
  });

  it('H1：停止後回覆還是 streaming 時再載入，直到變成 aborted，換模型再跑會回來', async () => {
    vi.useFakeTimers();
    chatHandler = (init) => {
      const signal = init?.signal ?? undefined;
      const encoder = new TextEncoder();
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          signal?.addEventListener('abort', () => controller.error(new DOMException('Aborted', 'AbortError')));
          controller.enqueue(
            encoder.encode(
              'event: meta\ndata: {"user_message_id":21,"assistant_message_id":22}\n\n' +
                'event: delta\ndata: {"text":"前半段"}\n\n'
            )
          );
        },
      });
      // 停止後第一次載入：後端還沒寫完（streaming）；第二次：已經是 aborted
      messageResponses = [
        [user(11, '問題一'), answer(12, '原本的回答'), user(21, '新問題'), answer(22, '前半段', 'streaming')],
        [user(11, '問題一'), answer(12, '原本的回答'), user(21, '新問題'), answer(22, '前半段', 'aborted')],
      ];
      messageFetchCount = 0;
      return new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
    };
    const wrapper = await mountReady();
    await wrapper.find('textarea').setValue('新問題');
    await wrapper.find('.send-btn').trigger('click');
    vi.advanceTimersByTime(60);
    await flushPromises();
    expect(wrapper.find('.stop-btn').exists()).toBe(true);

    await wrapper.find('.stop-btn').trigger('click');
    await flushPromises();
    await flushPromises();
    // 第一次重新載入還是 streaming：換模型再跑先不出現
    expect(wrapper.find('[data-testid="rerun-open-btn"]').exists()).toBe(false);

    vi.advanceTimersByTime(300);
    await flushPromises();
    await flushPromises();
    expect(messageFetchCount).toBeGreaterThanOrEqual(2);
    expect(wrapper.find('[data-testid="rerun-open-btn"]').exists()).toBe(true);
  });
});
