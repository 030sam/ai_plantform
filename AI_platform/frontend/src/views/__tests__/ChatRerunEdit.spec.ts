import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ChatView from '../ChatView.vue';

/**
 * T-48-F（D-048）：換模型再跑、重新生成、編輯訊息、後續用這份
 * - 快捷欄固定有「換模型再跑」（建議開關關閉時也有）；選單可選同一個模型或其他模型；不改右下角的選擇
 * - 多份回答並排顯示，標題是模型名稱；同一個模型第 2 次標「（第 2 次）」；標出「後續用這份」
 * - 重新生成用那份回答自己的模型；編輯後送出新文字；被擋時編輯框不關、草稿保留
 * - PDF 功能的回覆沒有重跑與重新生成按鈕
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

const FLASH = 'gemini-3.5-flash-lite';
const now = '2026-12-02T10:00:00Z';

function user(id: number, text: string, extra: Msg = {}): Msg {
  return { id, conversation_id: 1, role: 'user', status: 'completed', content_blocks: [{ type: 'text', text }], created_at: now, ...extra };
}
function answer(id: number, text: string, model: string, extra: Msg = {}): Msg {
  return {
    id,
    conversation_id: 1,
    role: 'assistant',
    status: 'completed',
    model,
    api_key_id: 7,
    content_blocks: [{ type: 'text', text }],
    metadata: null,
    created_at: now,
    ...extra,
  };
}

describe('ChatView.vue 換模型再跑／重新生成／編輯（D-048）', () => {
  let store: Record<string, string> = {};
  let messages: Msg[] = [];
  let actionCalls: Array<{ url: string; body: any }> = [];
  let contextCalls: string[] = [];
  let quickReplyCalls: string[] = [];
  let actionHandler: (url: string, body: any) => Response;

  const json = (data: unknown, status = 200) =>
    new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

  const okStream = (userId: number, asstId: number, text: string) =>
    new Response(
      sse([
        { event: 'meta', data: { user_message_id: userId, assistant_message_id: asstId } },
        { event: 'delta', data: { text } },
        { event: 'usage', data: { input_tokens: 10, output_tokens: 4, is_estimated: false } },
        { event: 'done', data: { status: 'completed' } },
      ]),
      { status: 200, headers: { 'Content-Type': 'text/event-stream' } }
    );

  beforeEach(() => {
    vi.restoreAllMocks();
    messages = [user(11, '問題一'), answer(12, '原本的回答', FLASH)];
    actionCalls = [];
    contextCalls = [];
    quickReplyCalls = [];
    actionHandler = (url, body) => {
      if (url.endsWith('/rerun')) {
        messages = [...messages, answer(20, '重跑的回答', body.model, { metadata: { rerun_of: 12 }, is_context_answer: false })];
        messages = messages.map((m) => (m.id === 12 ? { ...m, is_context_answer: true } : m));
        return okStream(11, 20, '重跑的回答');
      }
      return json({});
    };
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
        return json([{ id: 1, title: '重跑', is_pinned: false, updated_at: now }]);
      }
      if (url === '/api/conversations/1/messages') return json(messages);
      if (url === '/api/keys') return json([{ id: 7, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free' }]);
      if (/\/messages\/\d+\/(rerun|regenerate|edit)$/.test(url) && method === 'POST') {
        const body = JSON.parse(String(init?.body));
        actionCalls.push({ url, body });
        return actionHandler(url, body);
      }
      if (/\/messages\/\d+\/use-as-context$/.test(url) && method === 'POST') {
        contextCalls.push(url);
        messages = messages.map((m) => (m.role === 'assistant' ? { ...m, is_context_answer: m.id === 20 } : m));
        return json({ root_id: 12, context_answer_id: 20 });
      }
      if (/\/quick-replies$/.test(url)) {
        quickReplyCalls.push(url);
        return json({ message_id: 0, items: [], cached: false });
      }
      return json({});
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  async function mountReady() {
    const wrapper = mount(ChatView);
    await flushPromises();
    await flushPromises();
    return wrapper;
  }

  it('快捷欄的「換模型再跑」用同一個模型再跑一次，結果並排並標示第 2 次', async () => {
    const wrapper = await mountReady();
    const open = wrapper.find('[data-testid="rerun-open-btn"]');
    expect(open.exists()).toBe(true);
    expect(wrapper.find('[data-testid="quick-reply-bar"]').exists()).toBe(false);

    await open.trigger('click');
    expect(wrapper.find('[data-testid="rerun-menu"]').text()).toContain(`同一個模型再跑一次：${FLASH}`);
    await wrapper.find('[data-testid="rerun-start"]').trigger('click');
    await flushPromises();
    await flushPromises();

    expect(actionCalls).toEqual([{ url: '/api/conversations/1/messages/12/rerun', body: { model: FLASH, api_key_id: 7, thinking: true } }]);
    const group = wrapper.find('[data-testid="answer-group"]');
    expect(group.exists()).toBe(true);
    const names = group.findAll('[data-testid="role-name"]').map((n) => n.text());
    expect(names).toEqual([FLASH, `${FLASH}（第 2 次）`]);
    const cards = group.findAll('[data-testid="answer-card"]');
    expect(cards[0].find('[data-testid="context-tag"]').exists()).toBe(true);
    expect(cards[1].find('[data-testid="context-tag"]').exists()).toBe(false);
    expect(cards[1].find('[data-testid="use-as-context-btn"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="rerun-menu"]').exists()).toBe(false);
    expect(quickReplyCalls).toHaveLength(0); // 重跑的回答不產生建議
  });

  it('選單換成其他雲端模型；沒有金鑰的供應商不能選；不改右下角目前的模型', async () => {
    const wrapper = await mountReady();
    await wrapper.find('[data-testid="rerun-open-btn"]').trigger('click');
    await wrapper.find('[data-testid="rerun-mode-cloud"]').setValue(true);
    const select = wrapper.find('[data-testid="rerun-cloud-select"]');
    const claude = select.findAll('option').find((o) => o.attributes('value') === 'claude-sonnet-5-5')!;
    expect(claude.attributes('disabled')).toBeDefined();
    await select.setValue('gemma-4-31b');
    await wrapper.find('[data-testid="rerun-start"]').trigger('click');
    await flushPromises();
    await flushPromises();

    // D-059：使用者的「思考」偏好（預設開）一律帶上，由後端判斷模型能不能思考
    expect(actionCalls[0].body).toEqual({ model: 'gemma-4-31b', api_key_id: 7, thinking: true });
    const names = wrapper.findAll('[data-testid="answer-group"] [data-testid="role-name"]').map((n) => n.text());
    expect(names).toEqual([FLASH, 'gemma-4-31b']);
    expect(store.ai_platform_selected_model).toBe(FLASH);
  });

  it('按「後續用這份」切換後續上下文', async () => {
    messages = [
      user(11, '問題一'),
      answer(12, '原本的回答', FLASH, { is_context_answer: true }),
      answer(20, '重跑的回答', 'gemma-4-31b', { metadata: { rerun_of: 12 }, is_context_answer: false }),
    ];
    const wrapper = await mountReady();
    const cards = wrapper.findAll('[data-testid="answer-card"]');
    await cards[1].find('[data-testid="use-as-context-btn"]').trigger('click');
    await flushPromises();
    await flushPromises();
    expect(contextCalls).toEqual(['/api/conversations/1/messages/20/use-as-context']);
    const after = wrapper.findAll('[data-testid="answer-card"]');
    expect(after[1].find('[data-testid="context-tag"]').exists()).toBe(true);
    expect(after[0].find('[data-testid="use-as-context-btn"]').exists()).toBe(true);
  });

  it('重新生成用那份回答自己的模型，舊的從畫面移除', async () => {
    messages = [user(11, '問題一'), answer(12, '舊的回答', 'gemma-4-31b')];
    actionHandler = () => {
      messages = [user(11, '問題一'), answer(30, '新的回答', 'gemma-4-31b', { metadata: { rerun_of: 12 }, is_context_answer: true })];
      return okStream(11, 30, '新的回答');
    };
    const wrapper = await mountReady();
    await wrapper.find('[data-testid="regenerate-btn"]').trigger('click');
    await flushPromises();
    await flushPromises();

    expect(actionCalls).toEqual([
      { url: '/api/conversations/1/messages/12/regenerate', body: { model: 'gemma-4-31b', api_key_id: 7, thinking: true } },
    ]);
    expect(wrapper.text()).toContain('新的回答');
    expect(wrapper.text()).not.toContain('舊的回答');
    // 新的這份接手後續上下文 → 照常產生下一步建議
    expect(quickReplyCalls).toEqual(['/api/conversations/1/messages/30/quick-replies']);
  });

  it('編輯訊息：顯示會移除幾則訊息，送出新文字；被擋時編輯框不關、草稿保留', async () => {
    messages = [user(11, '問題一'), answer(12, '回答一', FLASH), user(13, '問題二'), answer(14, '回答二', FLASH)];
    let blocked = true;
    actionHandler = () => {
      if (blocked) {
        return json({ detail: { error: { code: 'KEY_UNUSABLE', message: '此金鑰不存在或已被刪除' } } }, 409);
      }
      messages = [user(40, '改過的問題一', { metadata: { edited_from: 11 } }), answer(41, '新的回答', FLASH)];
      return okStream(40, 41, '新的回答');
    };
    const wrapper = await mountReady();
    const editBtns = wrapper.findAll('[data-testid="edit-btn"]');
    expect(editBtns).toHaveLength(2);
    await editBtns[0].trigger('click');

    const textarea = wrapper.find('[data-testid="edit-textarea"]');
    expect((textarea.element as HTMLTextAreaElement).value).toBe('問題一');
    expect(wrapper.find('[data-testid="edit-note"]').text()).toContain('之後的 3 則訊息');
    await textarea.setValue('改過的問題一');
    await wrapper.find('[data-testid="edit-save"]').trigger('click');
    await flushPromises();
    await flushPromises();

    expect(actionCalls[0]).toEqual({
      url: '/api/conversations/1/messages/11/edit',
      body: { model: FLASH, api_key_id: 7, text: '改過的問題一', thinking: true },
    });
    expect(wrapper.find('[data-testid="edit-box"]').exists()).toBe(true);
    expect((wrapper.find('[data-testid="edit-textarea"]').element as HTMLTextAreaElement).value).toBe('改過的問題一');
    expect(wrapper.text()).toContain('此金鑰不存在或已被刪除');

    blocked = false;
    await wrapper.find('[data-testid="edit-save"]').trigger('click');
    await flushPromises();
    await flushPromises();
    expect(actionCalls).toHaveLength(2);
    expect(wrapper.find('[data-testid="edit-box"]').exists()).toBe(false);
    expect(wrapper.text()).toContain('改過的問題一');
    expect(wrapper.text()).not.toContain('回答二');
  });

  it('PDF 功能的回覆沒有重跑與重新生成，也不能編輯那則訊息', async () => {
    messages = [
      user(11, '摘要', { content_blocks: [{ type: 'file', attachment_id: 3, filename: 'a.pdf' }, { type: 'text', text: '摘要' }] }),
      answer(12, 'PDF 摘要', FLASH, { metadata: { action_id: 'summary' } }),
    ];
    const wrapper = await mountReady();
    expect(wrapper.find('[data-testid="rerun-open-btn"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="regenerate-btn"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="edit-btn"]').exists()).toBe(false);
  });
});
