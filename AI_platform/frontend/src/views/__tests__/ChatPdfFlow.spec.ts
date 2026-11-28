import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ChatView from '../ChatView.vue';

const MOCK_ACTIONS = [
  {
    id: 'summary',
    label: '摘要',
    description: '總覽與重點頁碼',
    pattern: 'map_reduce',
    params: [],
    cost_note: '呼叫次數 = 塊數 + 1',
  },
  {
    id: 'translate',
    label: '翻譯',
    description: '逐塊完整翻譯',
    pattern: 'map_only',
    params: [
      {
        name: 'target_language',
        type: 'enum',
        label: '目標語言',
        required: true,
        options: ['繁體中文', 'English', '日本語'],
        default: '繁體中文',
      },
    ],
    cost_note: '輸出量大',
  },
];

const MOCK_ATTACHMENT = {
  id: 7,
  conversation_id: 1,
  attachment_type: 'pdf',
  original_filename: '財報2026.pdf',
  mime_type: 'application/pdf',
  file_size_bytes: 102400,
  analysis: {
    page_count: 10,
    char_count: 8500,
    avg_chars_per_page: 850,
    low_text_pages: 0,
    is_scanned_suspected: false,
    scan_note: null,
  },
  created_at: '2026-11-26T10:00:00Z',
};

const MOCK_ESTIMATE_SUMMARY = {
  action_id: 'summary',
  strategy: 'map_reduce',
  chunk_count: 2,
  calls: { map: 2, reduce: 1, total: 3 },
  tokens: {
    document: 8200,
    input_low: 9200,
    input_high: 11200,
    output_low: 800,
    output_high: 2300,
    is_estimated: true,
  },
  cost: { usd_low: null, usd_high: null, reason: 'price_unknown' },
  rate_limit_hint: {
    source: 'reference',
    confidence: 'verified',
    rpm: 15,
    rpd: 500,
    note: '本機估算；以上游回應為準',
  },
  requires_confirmation: true,
  warnings: ['MAP_REDUCE_OVERHEAD', 'FREE_TIER_DATA_POLICY'],
  estimate_digest: 'sha256:summary-digest-1',
};

const MOCK_ESTIMATE_TRANSLATE = {
  action_id: 'translate',
  strategy: 'map_only',
  chunk_count: 3,
  calls: { map: 3, reduce: 0, total: 3 },
  tokens: {
    document: 8200,
    input_low: 9000,
    input_high: 10800,
    output_low: 8200,
    output_high: 12300,
    is_estimated: true,
  },
  cost: { usd_low: 0.012, usd_high: 0.025, reason: null },
  rate_limit_hint: null,
  requires_confirmation: true,
  warnings: ['FREE_TIER_DATA_POLICY'],
  estimate_digest: 'sha256:translate-digest-1',
};

function jsonResponse(data: any, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('ChatView.vue 第二階段 PDF 對話整合流程 (P2-13)', () => {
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

  it('預估確認卡串接、Map-Reduce 分塊進度更新與附件 chip 渲染', async () => {
    const encoder = new TextEncoder();
    let streamController: ReadableStreamDefaultController<Uint8Array> | null = null;
    let persistedMessages: any[] = [];
    let pdfRunReqBody: any = null;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();

      if (url === '/api/conversations' && method === 'GET') {
        return jsonResponse([{ id: 1, title: 'PDF 測試對話', is_pinned: false, updated_at: '2026-11-26T10:00:00Z' }]);
      }
      if (url === '/api/conversations/1/messages' && method === 'GET') {
        return jsonResponse(persistedMessages);
      }
      if (url === '/api/keys' && method === 'GET') {
        return jsonResponse([
          { id: 1, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free' },
        ]);
      }
      if (url === '/api/conversations/1/attachments' && method === 'GET') {
        return jsonResponse([MOCK_ATTACHMENT]);
      }
      if (url === '/api/pdf-actions' && method === 'GET') {
        return jsonResponse({ actions: MOCK_ACTIONS });
      }
      if (url === '/api/attachments/7/estimate' && method === 'POST') {
        return jsonResponse(MOCK_ESTIMATE_SUMMARY);
      }
      if (url === '/api/conversations/1/pdf-run' && method === 'POST') {
        pdfRunReqBody = JSON.parse(String(init?.body || '{}'));
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            streamController = controller;
            controller.enqueue(
              encoder.encode(
                'event: meta\ndata: {"user_message_id":10,"assistant_message_id":11,"action_id":"summary","strategy":"map_reduce","chunk_count":2}\n\n' +
                  'event: progress\ndata: {"phase":"map","index":1,"total":2,"status":"start","pages":"1-5"}\n\n'
              )
            );
          },
        });
        return new Response(stream, {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        });
      }
      return jsonResponse({});
    });

    const wrapper = mount(ChatView);
    await flushPromises();

    // 展開 PDF 工作面板，應載入附件與快速功能卡
    await wrapper.find('[data-testid="toggle-pdf-panel-btn"]').trigger('click');
    await flushPromises();

    expect(wrapper.find('[data-testid="pdf-workspace"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="attachment-item-7"]').exists()).toBe(true);

    // 點選「摘要」觸發預估並顯示預估確認卡
    await wrapper.find('[data-testid="action-btn-summary"]').trigger('click');
    await flushPromises();

    const estimateCard = wrapper.find('[data-testid="pdf-estimate-card"]');
    expect(estimateCard.exists()).toBe(true);
    expect(estimateCard.text()).toContain('~8,200');
    expect(estimateCard.text()).toContain('價格未知');

    // 點選確認執行
    await wrapper.find('[data-testid="confirm-run-btn"]').trigger('click');
    await flushPromises();

    expect(pdfRunReqBody.attachment_id).toBe(7);
    expect(pdfRunReqBody.estimate_digest).toBe('sha256:summary-digest-1');
    expect(wrapper.find('.attachment-chip').text()).toContain('財報2026.pdf');

    // 驗證 Map 第 1 / 2 塊進度
    expect(wrapper.text()).toContain('第 1 / 2 塊');
    expect(wrapper.text()).toContain('第 1-5 頁');

    // 推進到 Map 第 2 塊完成 -> Reduce 階段 -> delta -> done
    streamController!.enqueue(
      encoder.encode(
        'event: progress\ndata: {"phase":"map","index":1,"total":2,"status":"done","pages":"1-5"}\n\n' +
          'event: progress\ndata: {"phase":"map","index":2,"total":2,"status":"done","pages":"6-10"}\n\n' +
          'event: progress\ndata: {"phase":"reduce","index":1,"total":1,"status":"start"}\n\n'
      )
    );
    await flushPromises();
    expect(wrapper.text()).toContain('Reduce 整合中');

    persistedMessages = [
      {
        id: 10,
        conversation_id: 1,
        role: 'user',
        status: 'completed',
        content_blocks: [
          { type: 'text', text: '摘要' },
          { type: 'file', attachment_id: 7, mime_type: 'application/pdf', filename: '財報2026.pdf' },
        ],
        created_at: '2026-11-26T10:01:00Z',
      },
      {
        id: 11,
        conversation_id: 1,
        role: 'assistant',
        status: 'completed',
        model: 'gemini-3.5-flash-lite',
        content_blocks: [{ type: 'text', text: '最終整合摘要內容' }],
        usage: { input_tokens: 10000, output_tokens: 1200, is_estimated: true, calls: 3 },
        created_at: '2026-11-26T10:01:05Z',
      },
    ];

    streamController!.enqueue(
      encoder.encode(
        'event: delta\ndata: {"text":"最終整合摘要內容"}\n\n' +
          'event: usage\ndata: {"input_tokens":10000,"output_tokens":1200,"is_estimated":true,"calls":3}\n\n' +
          'event: done\ndata: {"status":"completed"}\n\n'
      )
    );
    streamController!.close();
    vi.advanceTimersByTime(60);
    await flushPromises();

    expect(wrapper.text()).toContain('最終整合摘要內容');
    expect(wrapper.text()).toContain('共 3 次呼叫');
  });

  it('翻譯 (map_only) 逐段 delta 即時顯示，點擊停止觸發 AbortController 並保留 aborted 進度說明', async () => {
    const encoder = new TextEncoder();
    let capturedSignal: AbortSignal | undefined;
    let streamController: ReadableStreamDefaultController<Uint8Array> | null = null;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();

      if (url === '/api/conversations' && method === 'GET') {
        return jsonResponse([{ id: 1, title: '翻譯對話', is_pinned: false, updated_at: '2026-11-26T10:00:00Z' }]);
      }
      if (url === '/api/conversations/1/messages' && method === 'GET') {
        return jsonResponse([]);
      }
      if (url === '/api/keys' && method === 'GET') {
        return jsonResponse([
          { id: 1, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free' },
        ]);
      }
      if (url === '/api/conversations/1/attachments' && method === 'GET') {
        return jsonResponse([MOCK_ATTACHMENT]);
      }
      if (url === '/api/pdf-actions' && method === 'GET') {
        return jsonResponse({ actions: MOCK_ACTIONS });
      }
      if (url === '/api/attachments/7/estimate' && method === 'POST') {
        return jsonResponse(MOCK_ESTIMATE_TRANSLATE);
      }
      if (url === '/api/conversations/1/pdf-run' && method === 'POST') {
        capturedSignal = init?.signal ?? undefined;
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            streamController = controller;
            capturedSignal?.addEventListener('abort', () => {
              const abortErr = new DOMException('Aborted', 'AbortError');
              controller.error(abortErr);
            });
            controller.enqueue(
              encoder.encode(
                'event: meta\ndata: {"user_message_id":20,"assistant_message_id":21,"action_id":"translate","strategy":"map_only","chunk_count":3}\n\n' +
                  'event: progress\ndata: {"phase":"map","index":1,"total":3,"status":"done","pages":"1-3"}\n\n' +
                  'event: delta\ndata: {"text":"第一段繁體中文譯文。"}\n\n' +
                  'event: progress\ndata: {"phase":"map","index":2,"total":3,"status":"start","pages":"4-6"}\n\n'
              )
            );
          },
        });
        return new Response(stream, {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        });
      }
      return jsonResponse({});
    });

    const wrapper = mount(ChatView);
    await flushPromises();

    await wrapper.find('[data-testid="toggle-pdf-panel-btn"]').trigger('click');
    await flushPromises();

    await wrapper.find('[data-testid="action-btn-translate"]').trigger('click');
    await flushPromises();

    await wrapper.find('[data-testid="confirm-run-btn"]').trigger('click');
    await flushPromises();

    // 推進 50ms 節流計時器，確認逐塊 delta 已即時渲染
    vi.advanceTimersByTime(60);
    await flushPromises();

    expect(wrapper.text()).toContain('逐塊翻譯串流中');
    expect(wrapper.text()).toContain('無 Reduce 階段');
    expect(wrapper.text()).toContain('第一段繁體中文譯文。');

    // 點擊停止生成
    expect(capturedSignal?.aborted).toBe(false);
    await wrapper.find('.stop-btn').trigger('click');
    await flushPromises();

    expect(capturedSignal?.aborted).toBe(true);
    expect(wrapper.find('.message-row.aborted').exists()).toBe(true);
    expect(wrapper.text()).toContain('已中止');
    expect(wrapper.text()).toContain('已完成前 1 塊分析並保留於本則紀錄');
    expect(wrapper.text()).toContain('不支援從中斷處續傳');
    expect(wrapper.text()).toContain('第一段繁體中文譯文。');
    expect(streamController).not.toBeNull();
  });

  it('SSE error 依硬性規範 #16 完整顯示所有欄位且缺值顯示「未提供」', async () => {
    const encoder = new TextEncoder();

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();

      if (url === '/api/conversations' && method === 'GET') {
        return jsonResponse([{ id: 1, title: '錯誤測試', is_pinned: false, updated_at: '2026-11-26T10:00:00Z' }]);
      }
      if (url === '/api/conversations/1/messages' && method === 'GET') {
        return jsonResponse([]);
      }
      if (url === '/api/keys' && method === 'GET') {
        return jsonResponse([
          { id: 1, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free' },
        ]);
      }
      if (url === '/api/conversations/1/attachments' && method === 'GET') {
        return jsonResponse([MOCK_ATTACHMENT]);
      }
      if (url === '/api/pdf-actions' && method === 'GET') {
        return jsonResponse({ actions: MOCK_ACTIONS });
      }
      if (url === '/api/attachments/7/estimate' && method === 'POST') {
        return jsonResponse(MOCK_ESTIMATE_SUMMARY);
      }
      if (url === '/api/conversations/1/pdf-run' && method === 'POST') {
        const payload =
          'event: meta\ndata: {"user_message_id":30,"assistant_message_id":31,"action_id":"summary","strategy":"map_reduce","chunk_count":2}\n\n' +
          'event: progress\ndata: {"phase":"map","index":1,"total":2,"status":"done","pages":"1-5"}\n\n' +
          'event: progress\ndata: {"phase":"map","index":2,"total":2,"status":"start","pages":"6-10"}\n\n' +
          'event: error\ndata: {"error":{"code":"RATE_LIMITED","http_status":429,"provider":"gemini","model":null,"api_key_alias":null,"message":"請求過於頻繁","upstream_message":null,"retry_after_seconds":null,"suspected_windows":[]},"phase":"map","index":2}\n\n' +
          'event: done\ndata: {"status":"failed"}\n\n';
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(encoder.encode(payload));
            controller.close();
          },
        });
        return new Response(stream, {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        });
      }
      return jsonResponse({});
    });

    const wrapper = mount(ChatView);
    await flushPromises();

    await wrapper.find('[data-testid="toggle-pdf-panel-btn"]').trigger('click');
    await flushPromises();
    await wrapper.find('[data-testid="action-btn-summary"]').trigger('click');
    await flushPromises();
    await wrapper.find('[data-testid="confirm-run-btn"]').trigger('click');
    await flushPromises();

    const errorCard = wrapper.find('.structured-error-card[role="alert"]');
    expect(errorCard.exists()).toBe(true);
    expect(errorCard.text()).toContain('HTTP 429');
    expect(errorCard.text()).toContain('RATE_LIMITED');
    expect(errorCard.text()).toContain('gemini');
    expect(errorCard.text()).toContain('map（第 2 塊）');
    expect(errorCard.text()).toContain('請求過於頻繁');
    expect(errorCard.text()).toContain('第 1～1 塊的中間分析結果已保存');

    // 缺漏欄位不可省略，必須顯示「未提供」
    const dds = errorCard.findAll('dd').map(el => el.text());
    expect(dds.filter(text => text === '未提供').length).toBeGreaterThanOrEqual(3);
  });

  it('一般純文字聊天流程維持正常', async () => {
    const encoder = new TextEncoder();
    let chatCalled = false;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();

      if (url === '/api/conversations' && method === 'GET') {
        return jsonResponse([{ id: 1, title: '一般對話', is_pinned: false, updated_at: '2026-11-26T10:00:00Z' }]);
      }
      if (url === '/api/conversations/1/messages' && method === 'GET') {
        return jsonResponse([]);
      }
      if (url === '/api/keys' && method === 'GET') {
        return jsonResponse([
          { id: 1, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free' },
        ]);
      }
      if (url === '/api/conversations/1/chat' && method === 'POST') {
        chatCalled = true;
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(
              encoder.encode(
                'event: meta\ndata: {"user_message_id":1,"assistant_message_id":2}\n\n' +
                  'event: delta\ndata: {"text":"純文字回覆OK"}\n\n' +
                  'event: done\ndata: {"status":"completed"}\n\n'
              )
            );
            controller.close();
          },
        });
        return new Response(stream, {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        });
      }
      return jsonResponse({});
    });

    const wrapper = mount(ChatView);
    await flushPromises();

    await wrapper.find('textarea').setValue('你好');
    await wrapper.find('.send-btn').trigger('click');
    await flushPromises();

    expect(chatCalled).toBe(true);
  });

  it('選取自架 API 模型時，PDF 預估與 /pdf-run 皆帶入 base_url 並清為無金鑰佔位', async () => {
    const encoder = new TextEncoder();
    let estimateReqBody: any = null;
    let pdfRunReqBody: any = null;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();

      if (url === '/api/conversations' && method === 'GET') {
        return jsonResponse([{ id: 1, title: '自架模型測試', is_pinned: false, updated_at: '2026-11-28T10:00:00Z' }]);
      }
      if (url === '/api/conversations/1/messages' && method === 'GET') {
        return jsonResponse([]);
      }
      if (url === '/api/keys' && method === 'GET') {
        return jsonResponse([
          { id: 1, alias: 'Gemini Free', provider: 'gemini', billing_mode: 'free' },
        ]);
      }
      if (url === '/api/conversations/1/attachments' && method === 'GET') {
        return jsonResponse([MOCK_ATTACHMENT]);
      }
      if (url === '/api/pdf-actions' && method === 'GET') {
        return jsonResponse({ actions: MOCK_ACTIONS });
      }
      if (url === '/api/attachments/7/estimate' && method === 'POST') {
        estimateReqBody = JSON.parse(String(init?.body || '{}'));
        return jsonResponse(MOCK_ESTIMATE_SUMMARY);
      }
      if (url === '/api/conversations/1/pdf-run' && method === 'POST') {
        pdfRunReqBody = JSON.parse(String(init?.body || '{}'));
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(
              encoder.encode(
                'event: meta\ndata: {"user_message_id":10,"assistant_message_id":11,"strategy":"direct","chunk_count":1}\n\n' +
                  'event: delta\ndata: {"text":"自架模型摘要結果"}\n\n' +
                  'event: done\ndata: {"status":"completed"}\n\n'
              )
            );
            controller.close();
          },
        });
        return new Response(stream, {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        });
      }
      return jsonResponse({});
    });

    const wrapper = mount(ChatView);
    await flushPromises();

    // 透過右下角模型選擇器切換至自架 API 模型
    await wrapper.find('.floating-trigger-btn').trigger('click');
    await wrapper.find('[data-tab="custom"]').trigger('click');
    await wrapper.find('#custom-api-base-url').setValue('http://127.0.0.1:11434/v1');
    await wrapper.find('#custom-model-id').setValue('qwen2.5:14b');
    await wrapper.find('.apply-custom-btn').trigger('click');
    await flushPromises();

    await wrapper.find('[data-testid="toggle-pdf-panel-btn"]').trigger('click');
    await flushPromises();
    await wrapper.find('[data-testid="action-btn-summary"]').trigger('click');
    await flushPromises();

    expect(estimateReqBody).toMatchObject({
      api_key_id: null,
      model: 'qwen2.5:14b',
      base_url: 'http://127.0.0.1:11434/v1',
      action_id: 'summary',
    });
    expect(wrapper.find('[data-testid="pdf-estimate-card"]').text()).toContain('自架 API');

    await wrapper.find('[data-testid="confirm-run-btn"]').trigger('click');
    await flushPromises();

    expect(pdfRunReqBody).toMatchObject({
      attachment_id: 7,
      api_key_id: null,
      model: 'qwen2.5:14b',
      base_url: 'http://127.0.0.1:11434/v1',
      action_id: 'summary',
      estimate_digest: MOCK_ESTIMATE_SUMMARY.estimate_digest,
    });
  });
});
