import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ChatView from '../ChatView.vue';

/** D-057：計算建立對話（POST /api/conversations）的次數 */
function countCreateCalls(spy: { mock: { calls: any[][] } }) {
  return spy.mock.calls.filter(
    ([u, i]) => String(u) === '/api/conversations' && ((i?.method as string) || 'GET').toUpperCase() === 'POST'
  ).length;
}

function jsonResponse(data: any, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('ChatView.vue 多對話獨立串流與切換隔離', () => {
  let store: Record<string, string> = {};

  beforeEach(() => {
    vi.useFakeTimers();
    vi.restoreAllMocks();
    store = {
      ai_platform_selected_model: 'gemini-3.5-flash-lite',
      ai_platform_selected_key_id: '1',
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
    vi.useRealTimers();
    store = {};
    vi.restoreAllMocks();
  });

  it('對話 1 生成中點擊「新增對話」，應切換為乾淨主畫面且不顯示任何思考/串流氣泡', async () => {
    const encoder = new TextEncoder();
    let ctrl1: ReadableStreamDefaultController<Uint8Array> | null = null;
    const convList: any[] = [
      { id: 1, title: '舊對話一', is_pinned: false, updated_at: '2026-11-28T10:00:00Z' },
    ];
    const msgsById: Record<number, any[]> = { 1: [] };

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();

      if (url === '/api/conversations' && method === 'GET') {
        return jsonResponse([...convList]);
      }
      if (url === '/api/conversations' && method === 'POST') {
        const created = { id: 2, title: '新對話', is_pinned: false, updated_at: '2026-11-28T10:01:00Z' };
        convList.unshift(created);
        msgsById[2] = [];
        return jsonResponse(created, 201);
      }
      if (url === '/api/conversations/1/messages' && method === 'GET') {
        return jsonResponse(msgsById[1]);
      }
      if (url === '/api/conversations/2/messages' && method === 'GET') {
        return jsonResponse(msgsById[2]);
      }
      if (url === '/api/keys' && method === 'GET') {
        return jsonResponse([{ id: 1, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free' }]);
      }
      if (url === '/api/conversations/1/chat' && method === 'POST') {
        msgsById[1] = [
          {
            id: 101,
            conversation_id: 1,
            role: 'user',
            status: 'completed',
            content_blocks: [{ type: 'text', text: '對話一的問題' }],
            created_at: '2026-11-28T10:00:10Z',
          },
          {
            id: 102,
            conversation_id: 1,
            role: 'assistant',
            status: 'completed',
            content_blocks: [{ type: 'text', text: '' }],
            created_at: '2026-11-28T10:00:10Z',
          },
        ];
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            ctrl1 = controller;
            controller.enqueue(
              encoder.encode(
                'event: meta\ndata: {"user_message_id":101,"assistant_message_id":102}\n\n' +
                  'event: delta\ndata: {"text":"對話一思考與回覆內容"}\n\n'
              )
            );
          },
        });
        return new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
      }
      return jsonResponse({});
    });

    const wrapper = mount(ChatView);
    await flushPromises();

    // 在對話 1 送出問題並開始串流
    await wrapper.find('textarea').setValue('對話一的問題');
    await wrapper.find('.send-btn').trigger('click');
    vi.advanceTimersByTime(60);
    await flushPromises();

    expect(wrapper.find('.streaming').exists()).toBe(true);
    expect(wrapper.text()).toContain('對話一思考與回覆內容');

    // 在對話 1 還在生成時按「新增對話」
    await wrapper.find('.new-chat-btn').trigger('click');
    await flushPromises();

    // 新對話 2 必須回到原本主畫面，且絕不出現未發問卻在思考/串流的氣泡
    expect(wrapper.find('.chat-main .empty-state').exists()).toBe(true);
    expect(wrapper.text()).toContain('今天想聊些什麼？');
    expect(wrapper.find('.streaming').exists()).toBe(false);
    expect(wrapper.find('.stop-btn').exists()).toBe(false);
    expect(wrapper.find('.send-btn').exists()).toBe(true);
    expect(wrapper.text()).not.toContain('對話一思考與回覆內容');
    // 左側對話 1 仍標記「生成中」
    expect(wrapper.find('.conv-streaming-pill').exists()).toBe(true);
    // D-057：按「新增對話」不建立對話，左側清單也不多出項目（送出第一則訊息才建立）
    expect(countCreateCalls(fetchSpy)).toBe(0);
    expect(wrapper.findAll('.conv-item')).toHaveLength(1);

    ctrl1!.close();
  });

  it('兩對話併發生成時各自獨立回填：背景對話 1 先完成不污染對話 2，且僅中止當前所屬對話', async () => {
    const encoder = new TextEncoder();
    let ctrl1: ReadableStreamDefaultController<Uint8Array> | null = null;
    let sig1: AbortSignal | undefined;
    let sig2: AbortSignal | undefined;

    const convList: any[] = [
      { id: 1, title: '舊對話一', is_pinned: false, updated_at: '2026-11-28T10:00:00Z' },
    ];
    const msgsById: Record<number, any[]> = { 1: [] };

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();

      if (url === '/api/conversations' && method === 'GET') {
        return jsonResponse([...convList]);
      }
      if (url === '/api/conversations' && method === 'POST') {
        const created = { id: 2, title: '新對話', is_pinned: false, updated_at: '2026-11-28T10:01:00Z' };
        convList.unshift(created);
        msgsById[2] = [];
        return jsonResponse(created, 201);
      }
      if (url === '/api/conversations/1/messages' && method === 'GET') {
        return jsonResponse([...msgsById[1]]);
      }
      if (url === '/api/conversations/2/messages' && method === 'GET') {
        return jsonResponse([...(msgsById[2] || [])]);
      }
      if (url === '/api/keys' && method === 'GET') {
        return jsonResponse([{ id: 1, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free' }]);
      }
      if (url === '/api/conversations/1/chat' && method === 'POST') {
        sig1 = init?.signal ?? undefined;
        msgsById[1] = [
          {
            id: 101,
            conversation_id: 1,
            role: 'user',
            status: 'completed',
            content_blocks: [{ type: 'text', text: '第一個對話提問' }],
            created_at: '2026-11-28T10:00:10Z',
          },
          {
            id: 102,
            conversation_id: 1,
            role: 'assistant',
            status: 'completed',
            content_blocks: [{ type: 'text', text: '' }],
            created_at: '2026-11-28T10:00:10Z',
          },
        ];
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            ctrl1 = controller;
            sig1?.addEventListener('abort', () => {
              controller.error(new DOMException('Aborted', 'AbortError'));
            });
            controller.enqueue(
              encoder.encode(
                'event: meta\ndata: {"user_message_id":101,"assistant_message_id":102}\n\n' +
                  'event: delta\ndata: {"text":"來自對話一的段落..."}\n\n'
              )
            );
          },
        });
        return new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
      }
      if (url === '/api/conversations/2/chat' && method === 'POST') {
        sig2 = init?.signal ?? undefined;
        msgsById[2] = [
          {
            id: 201,
            conversation_id: 2,
            role: 'user',
            status: 'completed',
            content_blocks: [{ type: 'text', text: '第二個對話提問' }],
            created_at: '2026-11-28T10:01:10Z',
          },
          {
            id: 202,
            conversation_id: 2,
            role: 'assistant',
            status: 'completed',
            content_blocks: [{ type: 'text', text: '' }],
            created_at: '2026-11-28T10:01:10Z',
          },
        ];
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            sig2?.addEventListener('abort', () => {
              controller.error(new DOMException('Aborted', 'AbortError'));
            });
            controller.enqueue(
              encoder.encode(
                'event: meta\ndata: {"user_message_id":201,"assistant_message_id":202}\n\n' +
                  'event: delta\ndata: {"text":"來自對話二的回答"}\n\n'
              )
            );
          },
        });
        return new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
      }
      return jsonResponse({});
    });

    const wrapper = mount(ChatView);
    await flushPromises();

    // 1. 對話 1 送出問題並進入生成中
    await wrapper.find('textarea').setValue('第一個對話提問');
    await wrapper.find('.send-btn').trigger('click');
    vi.advanceTimersByTime(60);
    await flushPromises();

    // 2. 按新增對話開啟對話 2，並在對話 1 未完成前立即送出對話 2 的提問
    await wrapper.find('.new-chat-btn').trigger('click');
    await flushPromises();
    // D-057：還沒送出前不建立對話、不出現在左側清單
    expect(countCreateCalls(fetchSpy)).toBe(0);
    expect(wrapper.findAll('.conv-item')).toHaveLength(1);
    await wrapper.find('textarea').setValue('第二個對話提問');
    await wrapper.find('.send-btn').trigger('click');
    vi.advanceTimersByTime(60);
    await flushPromises();
    // D-057 起送出前要先建立對話（多一次 POST），串流文字到達時 50ms 節流計時器才開始；再推進一次讓畫面更新
    vi.advanceTimersByTime(60);
    await flushPromises();
    // 送出第一則訊息時才建立對話，收到 meta（訊息已寫入）後出現在左側清單
    expect(countCreateCalls(fetchSpy)).toBe(1);
    expect(wrapper.findAll('.conv-item')).toHaveLength(2);

    // 此時正在觀看對話 2：只能看到對話 2 的提問與串流
    expect(wrapper.find('.streaming').exists()).toBe(true);
    expect(wrapper.text()).toContain('第二個對話提問');
    expect(wrapper.text()).toContain('來自對話二的回答');
    expect(wrapper.text()).not.toContain('第一個對話提問');
    expect(wrapper.text()).not.toContain('來自對話一的段落');

    // 3. 對話 1 在背景完成（同時使用者仍在觀看未完成的對話 2）
    msgsById[1][1] = {
      id: 102,
      conversation_id: 1,
      role: 'assistant',
      status: 'completed',
      model: 'gemini-3.5-flash-lite',
      content_blocks: [{ type: 'text', text: '對話一專屬最終答案' }],
      created_at: '2026-11-28T10:00:20Z',
    };
    ctrl1!.enqueue(
      encoder.encode(
        'event: delta\ndata: {"text":"對話一專屬最終答案"}\n\n' +
          'event: done\ndata: {"status":"completed"}\n\n'
      )
    );
    ctrl1!.close();
    vi.advanceTimersByTime(60);
    await flushPromises();

    // 對話 1 完成後，對話 2 的畫面與串流不得被覆蓋或竄入對話 1 答案
    expect(wrapper.find('.streaming').exists()).toBe(true);
    expect(wrapper.text()).toContain('第二個對話提問');
    expect(wrapper.text()).toContain('來自對話二的回答');
    expect(wrapper.text()).not.toContain('對話一專屬最終答案');

    // 4. 在對話 2 點擊停止僅會中止 sig2（若有別的進行中串流不會誤殺）
    // 先把對話 2 切換回對話 1 確認「哪個詢問回答哪個」
    const convItems = wrapper.findAll('.conv-item');
    const conv1Row = convItems.find(el => el.text().includes('舊對話一'));
    expect(conv1Row).toBeTruthy();
    await conv1Row!.trigger('click');
    await flushPromises();

    expect(wrapper.text()).toContain('第一個對話提問');
    expect(wrapper.text()).toContain('對話一專屬最終答案');
    expect(wrapper.text()).not.toContain('來自對話二的回答');
    // 回到已完成的對話 1 時不應出現停止按鈕
    expect(wrapper.find('.stop-btn').exists()).toBe(false);

    // 切回還在生成的對話 2：不可重複出現空的 AI 助手佔位氣泡，且停止按鈕只針對對話 2
    const conv2Row = wrapper.findAll('.conv-item').find(el => el.text().includes('新對話'));
    expect(conv2Row).toBeTruthy();
    await conv2Row!.trigger('click');
    await flushPromises();

    // 只有 1 則 history message (user) + 1 則 StreamingMessage (assistant)
    expect(wrapper.findAll('.message-history .message-row')).toHaveLength(1);
    expect(wrapper.find('.streaming').exists()).toBe(true);
    expect(wrapper.find('.stop-btn').exists()).toBe(true);

    expect(sig1?.aborted).toBe(false);
    expect(sig2?.aborted).toBe(false);
    await wrapper.find('.stop-btn').trigger('click');
    await flushPromises();
    expect(sig2?.aborted).toBe(true);
    expect(sig1?.aborted).toBe(false);
  });
});
