import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ChatView from '../ChatView.vue';

/**
 * T-E-F（D-049）：生圖（只接自架 OpenAI 相容生圖伺服器）
 * - 按「生圖」顯示設定面板，寫明哪些可以用、哪些不行；設定記在 localStorage
 * - 沒填網址或模型不能送出
 * - 輸入框文字當提示詞，送到 /images/generate（不走 /chat、不產生下一步建議）；完成後顯示生成的圖片
 * - 生圖的訊息沒有「編輯」「重新生成」「換模型再跑」
 * - 檢查沒過（訊息沒寫入）：顯示原因並把提示詞放回輸入框
 * - 生成中可以按「停止生圖」中止請求
 */

type Msg = Record<string, any>;

describe('ChatView.vue 生圖（D-049）', () => {
  let store: Record<string, string> = {};
  let messages: Msg[] = [];
  let genCalls: Array<{ body: any; signal?: AbortSignal | null }> = [];
  let chatCalls = 0;
  let quickReplyCalls = 0;
  let genHandler: (init?: RequestInit) => Promise<Response>;

  const json = (data: unknown, status = 200) =>
    new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

  function successHandler(body: any) {
    messages = [
      { id: 1, conversation_id: 1, role: 'user', status: 'completed', content_blocks: [{ type: 'text', text: body.prompt }], metadata: { image_generation: { size: body.size } }, created_at: '2026-12-02T10:00:00Z' },
      {
        id: 2,
        conversation_id: 1,
        role: 'assistant',
        status: 'completed',
        model: body.model,
        content_blocks: [{ type: 'image', attachment_id: 9, mime_type: 'image/png', filename: '生成圖片-20261202-100000.png' }],
        metadata: { image_generation: { size: body.size, width: 512, height: 512 } },
        created_at: '2026-12-02T10:00:05Z',
      },
    ];
    return json({
      user_message_id: 1,
      assistant_message_id: 2,
      attachment_id: 9,
      filename: '生成圖片-20261202-100000.png',
      mime_type: 'image/png',
      width: 512,
      height: 512,
      size: body.size,
    });
  }

  beforeEach(() => {
    vi.restoreAllMocks();
    messages = [];
    genCalls = [];
    chatCalls = 0;
    quickReplyCalls = 0;
    genHandler = async (init) => successHandler(JSON.parse(String(init?.body)));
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
        return json([{ id: 1, title: '生圖', is_pinned: false, updated_at: '2026-12-02T09:00:00Z' }]);
      }
      if (url === '/api/conversations/1/messages') return json(messages);
      if (url === '/api/keys') return json([{ id: 7, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free' }]);
      if (url === '/api/conversations/1/images/generate' && method === 'POST') {
        genCalls.push({ body: JSON.parse(String(init?.body)), signal: init?.signal });
        return genHandler(init);
      }
      if (url === '/api/conversations/1/chat') {
        chatCalls += 1;
        return json({});
      }
      if (/quick-replies$/.test(url)) {
        quickReplyCalls += 1;
        return json({ items: [] });
      }
      return json({});
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  async function openPanel(wrapper: ReturnType<typeof mount>, fill = true) {
    await wrapper.find('[data-testid="image-gen-toggle"]').trigger('click');
    if (fill) {
      await wrapper.find('[data-testid="image-gen-base-url"]').setValue('http://127.0.0.1:7860/v1');
      await wrapper.find('[data-testid="image-gen-model"]').setValue('sd-turbo');
    }
  }

  it('按「生圖」顯示設定面板與可用說明；沒填網址或模型不能送出；設定會記住', async () => {
    const wrapper = mount(ChatView);
    await flushPromises();
    expect(wrapper.find('[data-testid="image-gen-panel"]').exists()).toBe(false);

    await openPanel(wrapper, false);
    expect(wrapper.find('[data-testid="image-gen-panel"]').exists()).toBe(true);
    const support = wrapper.find('[data-testid="image-gen-support"]').text();
    expect(support).toContain('images/generations');
    expect(support).toContain('LM Studio');
    expect(support).toContain('Gemini');
    // D-061：寫明生圖跟對話模型無關，Google 生圖沒有免費額度
    expect(support).toContain('跟右下角選的對話模型無關');
    expect(support).toContain('沒有免費額度');

    await wrapper.find('textarea').setValue('一隻貓');
    expect(wrapper.find('.send-btn').attributes('disabled')).toBeDefined();
    expect(wrapper.find('[data-testid="image-gen-note"]').text()).toContain('請先填生圖網址與模型名稱');

    await wrapper.find('[data-testid="image-gen-base-url"]').setValue('http://127.0.0.1:7860/v1');
    await wrapper.find('[data-testid="image-gen-model"]').setValue('sd-turbo');
    await wrapper.find('[data-testid="image-gen-size"]').setValue('768x768');
    await flushPromises();
    expect(wrapper.find('.send-btn').attributes('disabled')).toBeUndefined();
    expect(JSON.parse(store.ai_platform_image_gen)).toEqual({
      model: 'sd-turbo',
      baseUrl: 'http://127.0.0.1:7860/v1',
      size: '768x768',
    });
  });

  it('送出提示詞會生圖並顯示圖片；不走 /chat、不產生建議；生圖訊息沒有編輯、重新生成、換模型再跑', async () => {
    const wrapper = mount(ChatView);
    await flushPromises();
    await openPanel(wrapper);
    await wrapper.find('textarea').setValue('夕陽下的海邊小鎮');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();
    await flushPromises();

    expect(genCalls).toHaveLength(1);
    expect(genCalls[0].body).toEqual({
      prompt: '夕陽下的海邊小鎮',
      model: 'sd-turbo',
      base_url: 'http://127.0.0.1:7860/v1',
      size: '512x512',
    });
    expect(chatCalls).toBe(0);
    expect(quickReplyCalls).toBe(0);

    const images = wrapper.find('[data-testid="message-images"]');
    expect(images.exists()).toBe(true);
    expect(images.classes()).toContain('generated');
    expect(images.find('img').attributes('src')).toBe('/api/attachments/9/content');
    expect(wrapper.find('[data-testid="image-gen-tag"]').text()).toContain('512x512');
    expect((wrapper.find('textarea').element as HTMLTextAreaElement).value).toBe('');

    expect(wrapper.find('[data-testid="edit-btn"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="regenerate-btn"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="rerun-open-btn"]').exists()).toBe(false);
  });

  it('檢查沒過（訊息沒寫入）時顯示原因，提示詞放回輸入框', async () => {
    genHandler = async () =>
      json(
        { detail: { error: { code: 'IMAGE_GEN_SELF_HOSTED_ONLY', http_status: 422, message: '目前只支援自架生圖伺服器', details: {} } } },
        422
      );
    const wrapper = mount(ChatView);
    await flushPromises();
    await openPanel(wrapper);
    await wrapper.find('textarea').setValue('一隻貓');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();
    await flushPromises();

    expect(genCalls).toHaveLength(1);
    expect(wrapper.find('.error-banner').text()).toContain('目前只支援自架生圖伺服器');
    expect((wrapper.find('textarea').element as HTMLTextAreaElement).value).toBe('一隻貓');
  });

  it('生成中可以按「停止生圖」中止請求', async () => {
    genHandler = (init) =>
      new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => {
          const err = new Error('aborted');
          err.name = 'AbortError';
          reject(err);
        });
      });
    const wrapper = mount(ChatView);
    await flushPromises();
    await openPanel(wrapper);
    await wrapper.find('textarea').setValue('一隻貓');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();

    const stop = wrapper.find('[data-testid="image-gen-stop-btn"]');
    expect(stop.exists()).toBe(true);
    expect(wrapper.find('[data-testid="image-gen-note"]').text()).toContain('正在生成圖片');
    await stop.trigger('click');
    await flushPromises();
    await flushPromises();

    expect(genCalls[0].signal?.aborted).toBe(true);
    expect(wrapper.find('[data-testid="image-gen-stop-btn"]').exists()).toBe(false);
    expect(wrapper.find('.error-banner').exists()).toBe(false);
  });
});
