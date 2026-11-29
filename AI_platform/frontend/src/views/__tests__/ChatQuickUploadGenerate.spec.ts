import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ChatView from '../ChatView.vue';
import type { AttachmentItem, EstimateResponse } from '../../api/attachments';

class MockXHR {
  static lastInstance: MockXHR | null = null;
  static uploadedItems: AttachmentItem[] = [];
  status = 201;
  responseText = '';
  upload: { onprogress?: (evt: ProgressEvent) => void } = {};
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onabort: (() => void) | null = null;
  openedMethod = '';
  openedUrl = '';
  aborted = false;
  sentBody: FormData | null = null;

  constructor() {
    MockXHR.lastInstance = this;
  }

  open(method: string, url: string) {
    this.openedMethod = method;
    this.openedUrl = url;
  }

  send(body: FormData) {
    this.sentBody = body;
  }

  abort() {
    this.aborted = true;
    this.onabort?.();
  }

  triggerProgress(loaded: number, total: number) {
    this.upload.onprogress?.({
      lengthComputable: true,
      loaded,
      total,
    } as ProgressEvent);
  }

  triggerLoad(status: number, jsonBody: unknown) {
    this.status = status;
    this.responseText = JSON.stringify(jsonBody);
    if (status >= 200 && status < 300 && jsonBody && typeof jsonBody === 'object' && 'id' in jsonBody) {
      MockXHR.uploadedItems = [...MockXHR.uploadedItems, jsonBody as AttachmentItem];
    }
    this.onload?.();
  }
}

function createAttachment(overrides: Partial<AttachmentItem> = {}): AttachmentItem {
  return {
    id: 21,
    conversation_id: 9,
    attachment_type: 'pdf',
    original_filename: '產品規格書.pdf',
    mime_type: 'application/pdf',
    file_size_bytes: 256000,
    analysis: {
      page_count: 3,
      char_count: 3200,
      avg_chars_per_page: 1066.7,
      low_text_pages: 0,
      is_scanned_suspected: false,
      scan_note: null,
    },
    created_at: '2026-11-28T10:00:00Z',
    ...overrides,
  };
}

function createDirectEstimate(actionId: 'summary' | 'custom' = 'custom'): EstimateResponse {
  return {
    action_id: actionId,
    strategy: 'direct',
    chunk_count: 1,
    calls: { map: 0, reduce: 0, total: 1 },
    tokens: {
      document: 1200,
      input_low: 1400,
      input_high: 1600,
      output_low: 250,
      output_high: 600,
      is_estimated: true,
    },
    cost: { usd_low: 0, usd_high: 0, reason: null },
    rate_limit_hint: {
      source: 'reference',
      confidence: 'verified',
      rpm: 15,
      rpd: 500,
      note: '本機估算；以上游回應為準',
    },
    requires_confirmation: false,
    warnings: [],
    estimate_digest: 'sha256:direct-1',
  };
}

function createMapReduceEstimate(actionId: 'summary' | 'custom' = 'summary'): EstimateResponse {
  return {
    action_id: actionId,
    strategy: 'map_reduce',
    chunk_count: 8,
    calls: { map: 8, reduce: 1, total: 9 },
    tokens: {
      document: 32000,
      input_low: 38000,
      input_high: 46000,
      output_low: 2000,
      output_high: 4500,
      is_estimated: true,
    },
    cost: { usd_low: 0.05, usd_high: 0.11, reason: null },
    rate_limit_hint: {
      source: 'reference',
      confidence: 'verified',
      rpm: 15,
      rpd: 500,
      note: '本機估算；以上游回應為準',
    },
    requires_confirmation: true,
    warnings: ['MAP_REDUCE_OVERHEAD'],
    estimate_digest: 'sha256:mr-8',
  };
}

function createSseStream(events: Array<{ event: string; data: unknown }>): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  const payload = events
    .map((ev) => `event: ${ev.event}\ndata: ${JSON.stringify(ev.data)}\n\n`)
    .join('');
  return new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(payload));
      controller.close();
    },
  });
}

async function dropPdfOnChat(wrapper: ReturnType<typeof mount>, file: File) {
  const chatMain = wrapper.find('.chat-main');
  await chatMain.trigger('dragenter', { dataTransfer: { types: ['Files'] } });
  await chatMain.trigger('drop', { dataTransfer: { types: ['Files'], files: [file] } });
  await flushPromises();
}

describe('ChatView.vue 直接上傳 PDF 與上傳後直接生成流程', () => {
  const originalXHR = globalThis.XMLHttpRequest;
  let store: Record<string, string> = {};

  beforeEach(() => {
    vi.restoreAllMocks();
    MockXHR.lastInstance = null;
    MockXHR.uploadedItems = [];
    (globalThis as any).XMLHttpRequest = MockXHR;
    store = {
      ai_platform_selected_model: 'gemini-2.5-flash',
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
    store = {};
    vi.restoreAllMocks();
  });

  function setupMockFetch(options: {
    initialConversations?: Array<{ id: number; title: string; is_pinned: boolean; updated_at: string }>;
    estimateResponse?: EstimateResponse;
    onEstimate?: (url: string, body: Record<string, unknown>) => void;
    onPdfRun?: (url: string, body: Record<string, unknown>) => void;
  } = {}) {
    const estimateResp = options.estimateResponse ?? createDirectEstimate('custom');
    const conversations = options.initialConversations ?? [
      { id: 9, title: '測試對話', is_pinned: false, updated_at: '2026-11-28T09:00:00Z' },
    ];

    return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();

      if (url === '/api/conversations' && method === 'GET') {
        return new Response(JSON.stringify(conversations), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url === '/api/conversations' && method === 'POST') {
        return new Response(
          JSON.stringify({ id: 9, title: '新對話', is_pinned: false, updated_at: '2026-11-28T10:00:00Z' }),
          { status: 201, headers: { 'Content-Type': 'application/json' } }
        );
      }
      if (/^\/api\/conversations\/\d+\/messages$/.test(url) && method === 'GET') {
        return new Response(JSON.stringify([]), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (/^\/api\/conversations\/\d+\/attachments$/.test(url) && method === 'GET') {
        return new Response(JSON.stringify(MockXHR.uploadedItems), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url === '/api/keys' && method === 'GET') {
        return new Response(
          JSON.stringify([{ id: 7, alias: 'Gemini Free', provider: 'google', billing_mode: 'free' }]),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }
      if (url === '/api/models/available' && method === 'GET') {
        return new Response(JSON.stringify({ models: [] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url === '/api/pdf-actions' && method === 'GET') {
        return new Response(
          JSON.stringify({
            actions: [
              { action_id: 'summary', label: '全文摘要', description: '生成摘要', pattern: 'map_reduce', params: [] },
              {
                action_id: 'custom',
                label: '自訂指令',
                description: '依指令處理',
                pattern: 'map_reduce',
                params: [{ name: 'instruction', label: '指令', type: 'text', required: true, max_length: 500 }],
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }
      if (/^\/api\/attachments\/\d+\/estimate$/.test(url) && method === 'POST') {
        const body = init?.body ? JSON.parse(String(init.body)) : {};
        options.onEstimate?.(url, body);
        return new Response(JSON.stringify(estimateResp), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (/^\/api\/conversations\/\d+\/pdf-run$/.test(url) && method === 'POST') {
        const body = init?.body ? JSON.parse(String(init.body)) : {};
        options.onPdfRun?.(url, body);
        return new Response(
          createSseStream([
            {
              event: 'meta',
              data: {
                attachment_id: body.attachment_id ?? 21,
                action_id: body.action_id ?? 'summary',
                strategy: estimateResp.strategy,
                chunk_count: estimateResp.chunk_count,
                provider: 'google',
                model: 'gemini-2.5-flash',
              },
            },
            {
              event: 'progress',
              data: { phase: 'direct', done: 1, total: 1, status: 'completed' },
            },
            { event: 'delta', data: { text: '這是從上傳 PDF 直接生成的分析結果。' } },
            { event: 'usage', data: { input_tokens: 1200, output_tokens: 45, cost_usd: 0 } },
            { event: 'done', data: { message_id: 501, conversation_id: 9, total_cost_usd: 0 } },
          ]),
          { status: 200, headers: { 'Content-Type': 'text/event-stream' } }
        );
      }
      return new Response('{}', { status: 200 });
    });
  }

  it('輸入列已移除「上傳 PDF」按鈕；拖放 PDF 時會自動建立對話、顯示進度並在輸入框掛載附件藥丸', async () => {
    setupMockFetch({ initialConversations: [] });

    const wrapper = mount(ChatView);
    await flushPromises();

    // PO 2026-11-28 決定：PDF 入口統一為「PDF 功能」按鈕＋拖放，輸入列不再有獨立的上傳按鈕
    expect(wrapper.find('[data-testid="quick-upload-pdf-btn"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="composer-pdf-file-input"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="toggle-pdf-panel-btn"]').exists()).toBe(true);

    const file = new File(['%PDF-1.4 content'], '產品規格書.pdf', { type: 'application/pdf' });
    await dropPdfOnChat(wrapper, file);

    expect(MockXHR.lastInstance).not.toBeNull();
    expect(MockXHR.lastInstance!.openedUrl).toBe('/api/conversations/9/attachments');

    MockXHR.lastInstance!.triggerProgress(128000, 256000);
    await flushPromises();
    const progressEl = wrapper.find('[data-testid="composer-upload-progress"]');
    expect(progressEl.exists()).toBe(true);
    expect(progressEl.text()).toContain('50%');

    MockXHR.lastInstance!.triggerLoad(201, createAttachment());
    await flushPromises();

    expect(wrapper.find('[data-testid="composer-upload-progress"]').exists()).toBe(false);
    const pill = wrapper.find('[data-testid="composer-pdf-pill"]');
    expect(pill.exists()).toBe(true);
    expect(pill.text()).toContain('產品規格書.pdf');
    expect(pill.text()).toContain('3 頁');
  });

  it('拖放 PDF 到對話區顯示遮罩，完成上傳並輸入指令送出後直接串流生成並清除掛載', async () => {
    const estimateCalls: Array<Record<string, unknown>> = [];
    const pdfRunCalls: Array<Record<string, unknown>> = [];

    setupMockFetch({
      estimateResponse: createDirectEstimate('custom'),
      onEstimate: (_url, body) => estimateCalls.push(body),
      onPdfRun: (_url, body) => pdfRunCalls.push(body),
    });

    const wrapper = mount(ChatView);
    await flushPromises();

    const chatMain = wrapper.find('.chat-main');
    await chatMain.trigger('dragenter', { dataTransfer: { types: ['Files'] } });
    expect(wrapper.find('[data-testid="chat-drop-overlay"]').exists()).toBe(true);

    const file = new File(['%PDF-1.4 drag'], '拖放簡報.pdf', { type: 'application/pdf' });
    await chatMain.trigger('drop', {
      dataTransfer: { types: ['Files'], files: [file] },
    });
    await flushPromises();

    expect(wrapper.find('[data-testid="chat-drop-overlay"]').exists()).toBe(false);
    expect(MockXHR.lastInstance).not.toBeNull();
    MockXHR.lastInstance!.triggerLoad(201, createAttachment({ original_filename: '拖放簡報.pdf' }));
    await flushPromises();

    await wrapper.find('textarea').setValue('請整理這份簡報的三個重點');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();

    expect(estimateCalls.length).toBe(1);
    expect(estimateCalls[0]).toMatchObject({
      action_id: 'custom',
      params: { instruction: '請整理這份簡報的三個重點' },
      model: 'gemini-2.5-flash',
    });

    expect(pdfRunCalls.length).toBe(1);
    expect(pdfRunCalls[0]).toMatchObject({
      attachment_id: 21,
      action_id: 'custom',
      estimate_digest: 'sha256:direct-1',
      params: { instruction: '請整理這份簡報的三個重點' },
    });

    expect(wrapper.text()).toContain('這是從上傳 PDF 直接生成的分析結果。');
    expect(wrapper.find('[data-testid="composer-pdf-pill"]').exists()).toBe(false);
  });

  it('已掛載單次呼叫短 PDF 且輸入框留空時，點擊送出會自動以 summary 動作直接生成', async () => {
    const estimateCalls: Array<Record<string, unknown>> = [];
    const pdfRunCalls: Array<Record<string, unknown>> = [];

    setupMockFetch({
      estimateResponse: createDirectEstimate('summary'),
      onEstimate: (_url, body) => estimateCalls.push(body),
      onPdfRun: (_url, body) => pdfRunCalls.push(body),
    });

    const wrapper = mount(ChatView);
    await flushPromises();

    const file = new File(['%PDF-1.4 short'], '短篇通知.pdf', { type: 'application/pdf' });
    await dropPdfOnChat(wrapper, file);

    MockXHR.lastInstance!.triggerLoad(201, createAttachment({ original_filename: '短篇通知.pdf' }));
    await flushPromises();

    const sendBtn = wrapper.find('.send-btn');
    expect((sendBtn.element as HTMLButtonElement).disabled).toBe(false);

    await sendBtn.trigger('click');
    await flushPromises();

    expect(estimateCalls[0]).toMatchObject({ action_id: 'summary', params: {} });
    expect(pdfRunCalls[0]).toMatchObject({ action_id: 'summary', estimate_digest: 'sha256:direct-1' });
    expect(wrapper.text()).toContain('這是從上傳 PDF 直接生成的分析結果。');
  });

  it('多區塊 Map-Reduce PDF 送出時會先打開分析工作區顯示預估確認卡而非直接呼叫 LLM；掃描檔則禁用送出', async () => {
    const pdfRunCalls: Array<Record<string, unknown>> = [];

    setupMockFetch({
      estimateResponse: createMapReduceEstimate('summary'),
      onPdfRun: (_url, body) => pdfRunCalls.push(body),
    });

    const wrapper = mount(ChatView);
    await flushPromises();

    // 1. 先測多區塊 Map-Reduce：應開啟確認卡而非直接送出 pdf-run
    const largeFile = new File(['%PDF-1.4 large'], '長篇年報.pdf', { type: 'application/pdf' });
    await dropPdfOnChat(wrapper, largeFile);

    MockXHR.lastInstance!.triggerLoad(
      201,
      createAttachment({
        id: 22,
        original_filename: '長篇年報.pdf',
        analysis: {
          page_count: 60,
          char_count: 90000,
          avg_chars_per_page: 1500,
          low_text_pages: 0,
          is_scanned_suspected: false,
          scan_note: null,
        },
      })
    );
    await flushPromises();

    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();

    expect(pdfRunCalls.length).toBe(0);
    expect(wrapper.find('[data-testid="pdf-workspace"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="confirm-run-btn"]').exists()).toBe(true);

    // 2. 改掛載掃描 PDF：應顯示掃描警示並禁用空白送出，且不應觸發估算/LLM
    // （此時 PDF 面板已開啟，依 D-035 拖放交給面板上傳；面板上傳完成同樣會掛到輸入框）
    const scannedFile = new File(['%PDF-1.4 scan'], '掃描合約.pdf', { type: 'application/pdf' });
    await dropPdfOnChat(wrapper, scannedFile);

    MockXHR.lastInstance!.triggerLoad(
      201,
      createAttachment({
        id: 23,
        original_filename: '掃描合約.pdf',
        analysis: {
          page_count: 10,
          char_count: 80,
          avg_chars_per_page: 8,
          low_text_pages: 10,
          is_scanned_suspected: true,
          scan_note: '10／10 頁幾乎沒有文字，可能是掃描檔；本系統不支援 OCR',
        },
      })
    );
    await flushPromises();

    const pill = wrapper.find('[data-testid="composer-pdf-pill"]');
    expect(pill.exists()).toBe(true);
    expect(pill.classes()).toContain('scanned');
    expect(pill.text()).toContain('掃描檔');
    expect((wrapper.find('.send-btn').element as HTMLButtonElement).disabled).toBe(true);
  });

  it('PDF 功能面板開啟時，拖放到聊天區會交給面板上傳，不走聊天快速上傳，遮罩文字也改為面板說明', async () => {
    setupMockFetch();
    const wrapper = mount(ChatView);
    await flushPromises();

    await wrapper.find('[data-testid="toggle-pdf-panel-btn"]').trigger('click');
    await flushPromises();
    expect(wrapper.find('[data-testid="pdf-workspace"]').exists()).toBe(true);

    const chatMain = wrapper.find('.chat-main');
    await chatMain.trigger('dragenter', { dataTransfer: { types: ['Files'] } });
    expect(wrapper.find('[data-testid="chat-drop-overlay"]').text()).toContain('PDF 功能面板');

    const file = new File(['%PDF-1.4 panel'], '面板文件.pdf', { type: 'application/pdf' });
    await chatMain.trigger('drop', { dataTransfer: { types: ['Files'], files: [file] } });
    await flushPromises();

    expect(MockXHR.lastInstance).not.toBeNull();
    expect(MockXHR.lastInstance!.openedUrl).toBe('/api/conversations/9/attachments');
    // 由面板的上傳卡顯示進度，聊天輸入框的上傳進度不出現
    expect(wrapper.find('[data-testid="upload-progress-card"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="composer-upload-progress"]').exists()).toBe(false);

    MockXHR.lastInstance!.triggerLoad(201, createAttachment({ id: 31, original_filename: '面板文件.pdf' }));
    await flushPromises();
    expect(wrapper.find('[data-testid="attachment-item-31"]').exists()).toBe(true);
  });

  it('面板已有附件（上傳區未顯示）時拖放，會新增到面板清單並設為目前檔案，舊檔保留', async () => {
    MockXHR.uploadedItems = [createAttachment({ id: 21, original_filename: '舊文件.pdf' })];
    setupMockFetch();
    const wrapper = mount(ChatView);
    await flushPromises();

    await wrapper.find('[data-testid="toggle-pdf-panel-btn"]').trigger('click');
    await flushPromises();
    expect(wrapper.find('[data-testid="attachment-item-21"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="pdf-dropzone"]').exists()).toBe(false);

    const file = new File(['%PDF-1.4 new'], '新文件.pdf', { type: 'application/pdf' });
    await wrapper.find('.chat-main').trigger('drop', { dataTransfer: { types: ['Files'], files: [file] } });
    await flushPromises();

    expect(wrapper.find('[data-testid="composer-upload-progress"]').exists()).toBe(false);
    MockXHR.lastInstance!.triggerLoad(201, createAttachment({ id: 22, original_filename: '新文件.pdf' }));
    await flushPromises();

    expect(wrapper.find('[data-testid="attachment-item-21"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="attachment-item-22"]').classes()).toContain('selected');
  });
});
