import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ChatView from '../ChatView.vue';
import MessageHistory from '../../components/MessageHistory.vue';

/**
 * T-P3-37（P3-23，D-046）：輸入框附圖
 * - 貼上截圖、拖放圖片 → 上傳並顯示縮圖；送出時 content_blocks 只帶 attachment_id 與檔名
 * - 每則最多 4 張
 * - 模型不能看圖時顯示說明並擋下送出
 * - 自架模型顯示「這個模型支援看圖」勾選
 * - 歷史訊息以縮圖顯示圖片
 */

let nextAttachmentId = 300;

class AutoXHR {
  static opened: string[] = [];
  status = 201;
  responseText = '';
  upload: { onprogress?: (evt: ProgressEvent) => void } = {};
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onabort: (() => void) | null = null;
  url = '';

  open(_method: string, url: string) {
    this.url = url;
    AutoXHR.opened.push(url);
  }

  send(body: FormData) {
    const file = body.get('file') as File;
    const id = nextAttachmentId++;
    this.status = 201;
    this.responseText = JSON.stringify({
      id,
      conversation_id: 9,
      attachment_type: 'image',
      original_filename: file.name,
      mime_type: file.type || 'image/png',
      file_size_bytes: file.size,
      analysis: null,
      image: { width: 32, height: 24 },
      created_at: '2026-11-30T10:00:00Z',
    });
    this.onload?.();
  }

  abort() {
    this.onabort?.();
  }
}

function sseStream(events: Array<{ event: string; data: unknown }>): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  const payload = events.map((ev) => `event: ${ev.event}\ndata: ${JSON.stringify(ev.data)}\n\n`).join('');
  return new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(payload));
      controller.close();
    },
  });
}

function png(name = 'shot.png'): File {
  return new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47, 1, 2, 3])], name, { type: 'image/png' });
}

describe('ChatView.vue 圖片輸入（D-046）', () => {
  const originalXHR = globalThis.XMLHttpRequest;
  let store: Record<string, string> = {};
  let chatBodies: Array<Record<string, any>> = [];
  let visionPuts: Array<Record<string, any>> = [];

  beforeEach(() => {
    vi.restoreAllMocks();
    AutoXHR.opened = [];
    nextAttachmentId = 300;
    chatBodies = [];
    visionPuts = [];
    (globalThis as any).XMLHttpRequest = AutoXHR;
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
  });

  afterEach(() => {
    (globalThis as any).XMLHttpRequest = originalXHR;
    vi.restoreAllMocks();
  });

  function setupFetch(vision: { supports_vision: boolean; source: string; custom_endpoint: boolean }) {
    let visionState = { ...vision };
    return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      const json = (data: unknown, status = 200) =>
        new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

      if (url === '/api/conversations' && method === 'GET') {
        return json([{ id: 9, title: '圖片對話', is_pinned: false, updated_at: '2026-11-30T09:00:00Z' }]);
      }
      if (url === '/api/conversations' && method === 'POST') {
        return json({ id: 9, title: '新對話', is_pinned: false, updated_at: '2026-11-30T10:00:00Z' }, 201);
      }
      if (/^\/api\/conversations\/\d+\/messages$/.test(url)) return json([]);
      if (/^\/api\/conversations\/\d+\/attachments$/.test(url)) return json([]);
      if (url === '/api/keys') {
        return json([{ id: 7, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free' }]);
      }
      if (url.startsWith('/api/vision-models/check')) {
        const model = new URL(url, 'http://x').searchParams.get('model');
        return json({ model, ...visionState });
      }
      if (url === '/api/vision-models' && method === 'PUT') {
        const body = JSON.parse(String(init?.body));
        visionPuts.push(body);
        visionState = { ...visionState, supports_vision: body.supports_vision };
        return json({ model: body.model, ...visionState });
      }
      if (/^\/api\/attachments\/\d+$/.test(url) && method === 'DELETE') {
        return new Response(null, { status: 204 });
      }
      if (/^\/api\/conversations\/\d+\/chat$/.test(url) && method === 'POST') {
        chatBodies.push(JSON.parse(String(init?.body)));
        return new Response(
          sseStream([
            { event: 'meta', data: { user_message_id: 1, assistant_message_id: 2 } },
            { event: 'delta', data: { text: '看到了' } },
            { event: 'usage', data: { input_tokens: 10, output_tokens: 3, is_estimated: false } },
            { event: 'done', data: { status: 'completed' } },
          ]),
          { status: 200, headers: { 'Content-Type': 'text/event-stream' } }
        );
      }
      return json({});
    });
  }

  // 尚未選對話時，附圖會自動建立對話（POST /api/conversations → id 9）
  async function mountChat() {
    const wrapper = mount(ChatView);
    await flushPromises();
    return wrapper;
  }

  async function pasteImages(wrapper: ReturnType<typeof mount>, files: File[]) {
    await wrapper.find('textarea').trigger('paste', {
      clipboardData: {
        items: files.map((f) => ({ kind: 'file', type: f.type, getAsFile: () => f })),
      },
    });
    await flushPromises();
    // 附圖後才會查詢模型能否看圖
    await flushPromises();
  }

  it('貼上截圖會上傳並顯示縮圖，送出時只帶 attachment_id 與檔名，送出後清空附圖區', async () => {
    setupFetch({ supports_vision: true, source: 'registry', custom_endpoint: false });
    const wrapper = await mountChat();

    await pasteImages(wrapper, [png('截圖.png')]);
    expect(AutoXHR.opened.some((u) => /\/api\/conversations\/\d+\/attachments$/.test(u))).toBe(true);
    expect(wrapper.findAll('[data-testid="composer-image-item"]').length).toBe(1);

    await wrapper.find('textarea').setValue('這張圖是什麼？');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();

    expect(chatBodies.length).toBe(1);
    expect(chatBodies[0].content_blocks).toEqual([
      { type: 'text', text: '這張圖是什麼？' },
      { type: 'image', attachment_id: 300, filename: '截圖.png' },
    ]);
    expect(JSON.stringify(chatBodies[0])).not.toContain('base64');
    expect(wrapper.find('[data-testid="composer-image-bar"]').exists()).toBe(false);
  });

  it('只附圖片不打字也可以送出', async () => {
    setupFetch({ supports_vision: true, source: 'registry', custom_endpoint: false });
    const wrapper = await mountChat();
    await pasteImages(wrapper, [png()]);
    expect(wrapper.find('.send-btn').attributes('disabled')).toBeUndefined();
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();
    expect(chatBodies[0].content_blocks).toEqual([{ type: 'image', attachment_id: 300, filename: 'shot.png' }]);
  });

  it('拖放圖片走附圖流程，不會變成 PDF 附件', async () => {
    setupFetch({ supports_vision: true, source: 'registry', custom_endpoint: false });
    const wrapper = await mountChat();
    const chatMain = wrapper.find('.chat-main');
    await chatMain.trigger('dragenter', { dataTransfer: { types: ['Files'] } });
    await chatMain.trigger('drop', { dataTransfer: { types: ['Files'], files: [png('a.png'), png('b.png')] } });
    await flushPromises();

    expect(wrapper.findAll('[data-testid="composer-image-item"]').length).toBe(2);
    expect(wrapper.find('[data-testid="composer-pdf-pill"]').exists()).toBe(false);
  });

  it('每則最多 4 張，多的不加入並提示；移除縮圖會刪掉伺服器上的暫存圖片', async () => {
    const fetchSpy = setupFetch({ supports_vision: true, source: 'registry', custom_endpoint: false });
    const wrapper = await mountChat();
    await pasteImages(wrapper, [png('1.png'), png('2.png'), png('3.png'), png('4.png'), png('5.png')]);

    expect(wrapper.findAll('[data-testid="composer-image-item"]').length).toBe(4);
    expect(wrapper.text()).toContain('最多附 4 張');
    expect(wrapper.find('[data-testid="attach-image-btn"]').attributes('disabled')).toBeDefined();

    await wrapper.find('[data-testid="composer-image-remove"]').trigger('click');
    await flushPromises();
    expect(wrapper.findAll('[data-testid="composer-image-item"]').length).toBe(3);
    expect(fetchSpy.mock.calls.some(([u, i]) => /\/api\/attachments\/\d+$/.test(String(u)) && i?.method === 'DELETE')).toBe(true);
  });

  it('雲端模型不能看圖時顯示說明並擋下送出', async () => {
    setupFetch({ supports_vision: false, source: 'registry', custom_endpoint: false });
    const wrapper = await mountChat();
    await pasteImages(wrapper, [png()]);

    expect(wrapper.find('[data-testid="composer-vision-note"]').text()).toContain('不能看圖');
    await wrapper.find('textarea').setValue('看圖');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();
    expect(chatBodies.length).toBe(0);
    // 圖片保留在附圖區，讓使用者換模型後再送
    expect(wrapper.findAll('[data-testid="composer-image-item"]').length).toBe(1);
  });

  it('自架模型顯示「支援看圖」勾選，勾選後即可送出', async () => {
    store.ai_platform_custom_base_url = 'http://127.0.0.1:1234/v1';
    store.ai_platform_selected_model = 'google/gemma-4-e2b';
    setupFetch({ supports_vision: false, source: 'user', custom_endpoint: true });
    const wrapper = await mountChat();
    await pasteImages(wrapper, [png()]);

    const toggle = wrapper.find('[data-testid="self-hosted-vision-toggle"] input');
    expect(toggle.exists()).toBe(true);
    expect((toggle.element as HTMLInputElement).checked).toBe(false);

    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();
    expect(chatBodies.length).toBe(0);

    (toggle.element as HTMLInputElement).checked = true;
    await toggle.trigger('change');
    await flushPromises();
    expect(visionPuts).toEqual([
      { model: 'google/gemma-4-e2b', base_url: 'http://127.0.0.1:1234/v1', supports_vision: true },
    ]);

    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();
    expect(chatBodies.length).toBe(1);
    expect(chatBodies[0].base_url).toBe('http://127.0.0.1:1234/v1');
  });
});

describe('MessageHistory.vue 圖片縮圖（D-046）', () => {
  it('圖片區塊以 /api/attachments/{id}/content 顯示縮圖，文字照常顯示', () => {
    const wrapper = mount(MessageHistory, {
      props: {
        messages: [
          {
            id: 1,
            conversation_id: 9,
            role: 'user',
            status: 'completed',
            content_blocks: [
              { type: 'text', text: '請看圖' },
              { type: 'image', attachment_id: 42, filename: '畫面.png' },
            ],
            created_at: '2026-11-30T10:00:00Z',
          },
        ],
      },
    });
    const imgs = wrapper.findAll('[data-testid="message-images"] img');
    expect(imgs.length).toBe(1);
    expect(imgs[0].attributes('src')).toBe('/api/attachments/42/content');
    expect(imgs[0].attributes('alt')).toBe('畫面.png');
    expect(wrapper.text()).toContain('請看圖');
  });
});
