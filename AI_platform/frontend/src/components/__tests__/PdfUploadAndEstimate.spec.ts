import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import { h } from 'vue';
import PdfUploadZone from '../pdf/PdfUploadZone.vue';
import PdfEstimateCard from '../pdf/PdfEstimateCard.vue';
import {
  uploadAttachment,
  listAttachments,
  deleteAttachment,
  estimateAttachment,
  fetchPdfActions,
  getFriendlyErrorMessage,
  AttachmentApiError,
  type AttachmentItem,
  type EstimateResponse,
  type StructuredErrorPayload,
} from '../../api/attachments';

function createNormalAttachment(overrides: Partial<AttachmentItem> = {}): AttachmentItem {
  return {
    id: 7,
    conversation_id: 3,
    attachment_type: 'pdf',
    original_filename: '報告.pdf',
    mime_type: 'application/pdf',
    file_size_bytes: 1843200,
    analysis: {
      page_count: 42,
      char_count: 51320,
      avg_chars_per_page: 1221.9,
      low_text_pages: 1,
      is_scanned_suspected: false,
      scan_note: null,
    },
    created_at: '2026-11-26T08:00:00Z',
    ...overrides,
  };
}

function createScannedAttachment(): AttachmentItem {
  return createNormalAttachment({
    id: 8,
    original_filename: '掃描合約.pdf',
    analysis: {
      page_count: 42,
      char_count: 420,
      avg_chars_per_page: 10.0,
      low_text_pages: 38,
      is_scanned_suspected: true,
      scan_note: '38／42 頁幾乎沒有文字，可能是掃描檔；可先執行 OCR 文字辨識',
    },
  });
}

function createEstimate(overrides: Partial<EstimateResponse> = {}): EstimateResponse {
  return {
    action_id: 'summary',
    strategy: 'map_reduce',
    chunk_count: 15,
    calls: { map: 15, reduce: 1, total: 16 },
    tokens: {
      document: 48200,
      input_low: 58800,
      input_high: 74200,
      output_low: 2750,
      output_high: 7500,
      is_estimated: true,
    },
    cost: {
      usd_low: 0.12,
      usd_high: 0.24,
      reason: null,
    },
    rate_limit_hint: {
      source: 'reference',
      confidence: 'verified',
      rpm: 15,
      rpd: 500,
      note: '本機估算；以上游回應為準',
    },
    requires_confirmation: true,
    warnings: ['MAP_REDUCE_OVERHEAD', 'FREE_TIER_DATA_POLICY'],
    estimate_digest: 'sha256:9f2c1234',
    ...overrides,
  };
}

class MockXHR {
  static lastInstance: MockXHR | null = null;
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
    this.onload?.();
  }
}

describe('attachments.ts API Client 與錯誤碼對應', () => {
  const originalXHR = globalThis.XMLHttpRequest;

  beforeEach(() => {
    vi.restoreAllMocks();
    MockXHR.lastInstance = null;
    (globalThis as any).XMLHttpRequest = MockXHR;
  });

  afterEach(() => {
    (globalThis as any).XMLHttpRequest = originalXHR;
    vi.restoreAllMocks();
  });

  it('涵蓋所有規範錯誤碼對應的繁體中文友善文案', () => {
    const cases: Array<[string, string]> = [
      ['ATTACHMENT_TOO_LARGE', '上限'],
      ['ATTACHMENT_TYPE_UNSUPPORTED', 'PDF'],
      ['PDF_ENCRYPTED', '密碼'],
      ['PDF_UNREADABLE', '損毀'],
      ['PDF_TOO_MANY_PAGES', '頁數'],
      ['PDF_SCANNED_SUSPECTED', '掃描'],
      ['ACTION_PARAM_INVALID', '參數'],
      ['ACTION_DOC_TOO_LONG', '長度'],
      ['ESTIMATE_NOT_CONFIRMED', '確認'],
      ['ESTIMATE_STALE', '過期'],
      ['KEY_UNUSABLE', '金鑰'],
      ['QUOTA_HARD_LIMIT', '硬上限'],
      ['PRICE_UNKNOWN', '單價'],
    ];

    // P3-02：檢索相關錯誤直接顯示後端文字（後端訊息已是給使用者看的說明）
    expect(getFriendlyErrorMessage('RETRIEVAL_NO_MATCH', '文件中找不到與問題相關的段落')).toBe(
      '文件中找不到與問題相關的段落'
    );
    expect(getFriendlyErrorMessage('EMBEDDING_NOT_READY', '尚未下載 Embedding 模型')).toBe('尚未下載 Embedding 模型');

    for (const [code, keyword] of cases) {
      const msg = getFriendlyErrorMessage(code);
      expect(msg).toContain(keyword);
    }
  });

  it('uploadAttachment 支援 XHR 進度追蹤、HTTP 200 去重與 AbortController 取消', async () => {
    const file = new File(['%PDF-1.4 dummy'], 'report.pdf', { type: 'application/pdf' });
    const progressValues: number[] = [];

    const promise = uploadAttachment(3, file, {
      onProgress: (p) => progressValues.push(p),
    });

    const xhr = MockXHR.lastInstance!;
    expect(xhr.openedMethod).toBe('POST');
    expect(xhr.openedUrl).toBe('/api/conversations/3/attachments');

    xhr.triggerProgress(50, 100);
    expect(progressValues).toContain(50);

    const payload = createNormalAttachment();
    xhr.triggerLoad(200, payload);
    const result = await promise;
    expect(result.id).toBe(7);
    expect(result.deduplicated).toBe(true);
    expect(progressValues[progressValues.length - 1]).toBe(100);

    // 測試取消上傳
    const controller = new AbortController();
    const abortPromise = uploadAttachment(3, file, { signal: controller.signal });
    const xhr2 = MockXHR.lastInstance!;
    controller.abort();
    expect(xhr2.aborted).toBe(true);
    await expect(abortPromise).rejects.toMatchObject({ name: 'AbortError' });
  });

  it('uploadAttachment 在 422 / 413 失敗時拋出帶友善文案的 AttachmentApiError', async () => {
    const file = new File(['bad'], 'encrypted.pdf', { type: 'application/pdf' });
    const promise = uploadAttachment(3, file);
    MockXHR.lastInstance!.triggerLoad(422, {
      detail: {
        error: {
          code: 'PDF_ENCRYPTED',
          http_status: 422,
          message: 'PDF 需要密碼',
        },
      },
    });

    await expect(promise).rejects.toBeInstanceOf(AttachmentApiError);
    try {
      await promise;
    } catch (err: any) {
      expect(err.code).toBe('PDF_ENCRYPTED');
      expect(err.status).toBe(422);
      expect(err.friendlyMessage).toContain('密碼');
    }
  });

  it('listAttachments / deleteAttachment / estimateAttachment / fetchPdfActions 呼叫正確端點', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url === '/api/conversations/3/attachments') {
        return new Response(JSON.stringify([createNormalAttachment()]), { status: 200 });
      }
      if (url === '/api/attachments/7') {
        return new Response(null, { status: 204 });
      }
      if (url === '/api/attachments/7/estimate') {
        return new Response(JSON.stringify(createEstimate()), { status: 200 });
      }
      if (url === '/api/pdf-actions') {
        return new Response(JSON.stringify({ actions: [{ id: 'summary', label: '摘要', pattern: 'map_reduce', params: [] }] }), {
          status: 200,
        });
      }
      return new Response('{}', { status: 404 });
    });

    const list = await listAttachments(3);
    expect(list).toHaveLength(1);
    await deleteAttachment(7);
    const est = await estimateAttachment(7, { api_key_id: 1, model: 'gemini-3.5-flash-lite', action_id: 'summary' });
    expect(est.estimate_digest).toBe('sha256:9f2c1234');
    const actions = await fetchPdfActions();
    expect(actions[0].id).toBe('summary');
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });
});

describe('PdfUploadZone.vue', () => {
  const originalXHR = globalThis.XMLHttpRequest;

  beforeEach(() => {
    vi.restoreAllMocks();
    MockXHR.lastInstance = null;
    (globalThis as any).XMLHttpRequest = MockXHR;
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify([]), { status: 200 }));
  });

  afterEach(() => {
    (globalThis as any).XMLHttpRequest = originalXHR;
    vi.restoreAllMocks();
  });

  it('顯示上傳進度並支援取消上傳，取消後恢復待機且不顯示錯誤卡', async () => {
    const wrapper = mount(PdfUploadZone, {
      props: { conversationId: 3 },
    });
    await flushPromises();

    const fileInput = wrapper.find('[data-testid="pdf-file-input"]');
    const file = new File(['%PDF-1.4'], 'test.pdf', { type: 'application/pdf' });
    Object.defineProperty(fileInput.element, 'files', { value: [file], configurable: true });
    await fileInput.trigger('change');

    expect(wrapper.find('[data-testid="upload-progress-card"]').exists()).toBe(true);
    MockXHR.lastInstance!.triggerProgress(40, 100);
    await flushPromises();
    expect(wrapper.find('[data-testid="upload-progress-card"]').text()).toContain('40%');

    await wrapper.find('[data-testid="cancel-upload-btn"]').trigger('click');
    await flushPromises();

    expect(MockXHR.lastInstance!.aborted).toBe(true);
    expect(wrapper.find('[data-testid="upload-progress-card"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="upload-error-card"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="pdf-dropzone"]').exists()).toBe(true);
  });

  it('上傳遇 PDF_ENCRYPTED (422) 時顯示對應繁體中文錯誤提示且不含路徑', async () => {
    const wrapper = mount(PdfUploadZone, {
      props: { conversationId: 3 },
    });
    await flushPromises();

    const fileInput = wrapper.find('[data-testid="pdf-file-input"]');
    const file = new File(['%PDF-1.4'], 'locked.pdf', { type: 'application/pdf' });
    Object.defineProperty(fileInput.element, 'files', { value: [file], configurable: true });
    await fileInput.trigger('change');

    MockXHR.lastInstance!.triggerLoad(422, {
      error: {
        code: 'PDF_ENCRYPTED',
        http_status: 422,
        message: '此 PDF 已加密',
      },
    });
    await flushPromises();

    const errCard = wrapper.find('[data-testid="upload-error-card"]');
    expect(errCard.exists()).toBe(true);
    expect(errCard.text()).toContain('PDF_ENCRYPTED');
    expect(errCard.text()).toContain('密碼');
  });

  it('已上傳附件支援混合型警示、掃描檔警示與刪除附件', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      if (String(input) === '/api/attachments/7' && init?.method === 'DELETE') {
        return new Response(null, { status: 204 });
      }
      return new Response('[]', { status: 200 });
    });

    const mixedAttachment = createNormalAttachment({
      analysis: {
        page_count: 10,
        char_count: 2000,
        avg_chars_per_page: 200,
        low_text_pages: 7,
        is_scanned_suspected: false,
        scan_note: null,
      },
    });

    const wrapper = mount(PdfUploadZone, {
      props: {
        conversationId: 3,
        attachments: [mixedAttachment],
        selectedAttachmentId: 7,
      },
    });

    expect(wrapper.find('[data-testid="mixed-low-text-warning"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="mixed-low-text-warning"]').text()).toContain('7 / 10 頁文字極少');

    await wrapper.find('[data-testid="delete-attachment-7"]').trigger('click');
    await flushPromises();

    expect(fetchMock).toHaveBeenCalledWith('/api/attachments/7', expect.objectContaining({ method: 'DELETE' }));
    expect(wrapper.emitted('deleted')).toEqual([[7]]);

    // 掃描疑似檔提示
    await wrapper.setProps({
      attachments: [createScannedAttachment()],
      selectedAttachmentId: 8,
    });
    const scannedBox = wrapper.find('[data-testid="scanned-warning-box"]');
    expect(scannedBox.exists()).toBe(true);
    expect(scannedBox.text()).toContain('38／42 頁幾乎沒有文字');
    expect(scannedBox.text()).toContain('可先執行 OCR 文字辨識');
    expect(scannedBox.text()).not.toContain('不支援 OCR');
  });

  it('拖放到上傳區只由本元件上傳一次，事件不冒泡到外層聊天區（避免重複上傳）', async () => {
    let xhrCount = 0;
    (globalThis as any).XMLHttpRequest = class extends MockXHR {
      constructor() {
        super();
        xhrCount++;
      }
    };
    const parentDragEnter = vi.fn();
    const parentDragOver = vi.fn();
    const parentDrop = vi.fn();

    // 模擬 ChatView 的 .chat-main：外層也掛著拖放處理
    const wrapper = mount({
      render: () =>
        h(
          'div',
          { class: 'chat-main', onDragenter: parentDragEnter, onDragover: parentDragOver, onDrop: parentDrop },
          [h(PdfUploadZone, { conversationId: 3 })]
        ),
    });
    await flushPromises();

    const zone = wrapper.find('[data-testid="pdf-dropzone"]');
    const file = new File(['%PDF-1.4 drop'], '拖放.pdf', { type: 'application/pdf' });
    await zone.trigger('dragenter', { dataTransfer: { types: ['Files'] } });
    await zone.trigger('dragover', { dataTransfer: { types: ['Files'] } });
    await zone.trigger('drop', { dataTransfer: { types: ['Files'], files: [file] } });
    await flushPromises();

    expect(xhrCount).toBe(1);
    expect(parentDragEnter).not.toHaveBeenCalled();
    expect(parentDragOver).not.toHaveBeenCalled();
    expect(parentDrop).not.toHaveBeenCalled();
  });

  it('停用時拖放到上傳區不上傳，也不交給外層聊天區處理', async () => {
    let xhrCount = 0;
    (globalThis as any).XMLHttpRequest = class extends MockXHR {
      constructor() {
        super();
        xhrCount++;
      }
    };
    const parentDrop = vi.fn();
    const wrapper = mount({
      render: () => h('div', { onDrop: parentDrop }, [h(PdfUploadZone, { conversationId: 3, disabled: true })]),
    });
    await flushPromises();

    const file = new File(['%PDF-1.4 drop'], '拖放.pdf', { type: 'application/pdf' });
    await wrapper.find('[data-testid="pdf-dropzone"]').trigger('drop', {
      dataTransfer: { types: ['Files'], files: [file] },
    });
    await flushPromises();

    expect(xhrCount).toBe(0);
    expect(parentDrop).not.toHaveBeenCalled();
  });
});

describe('PdfEstimateCard.vue', () => {
  it('預估 Token 與費用帶 ~ 標記，免費 Key 顯示預計呼叫次數、隱私提醒與已查證參考上限', () => {
    const wrapper = mount(PdfEstimateCard, {
      props: {
        attachment: createNormalAttachment(),
        estimate: createEstimate(),
        actionLabel: '摘要',
        billingMode: 'free',
        keyAlias: 'Gemini 個人',
        modelName: 'gemini-3.5-flash-lite',
      },
    });

    const text = wrapper.text();
    expect(text).toContain('~48,200');
    expect(text).toContain('~58,800');
    expect(text).toContain('~74,200');
    expect(text).toContain('16 次');
    expect(text).toContain('本機預估');
    expect(wrapper.find('[data-testid="free-tier-notice"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="rate-limit-hint-box"]').text()).toContain('官方參考值 [已查證]');
    expect(wrapper.find('[data-testid="rate-limit-hint-box"]').text()).toContain('RPM 15');
    expect(wrapper.find('[data-testid="rate-limit-hint-box"]').text()).toContain('RPD 500');
    expect(wrapper.find('[data-testid="confirm-run-btn"]').exists()).toBe(true);
  });

  it('單價未知時明確顯示「價格未知」與 PRICE_UNKNOWN 提示，不顯示 $0.00', () => {
    const wrapper = mount(PdfEstimateCard, {
      props: {
        attachment: createNormalAttachment(),
        estimate: createEstimate({
          cost: { usd_low: null, usd_high: null, reason: 'price_unknown' },
        }),
        actionLabel: '摘要',
        billingMode: 'paid',
        keyAlias: 'Anthropic Paid',
        modelName: 'claude-sonnet-5-5',
      },
    });

    const costRow = wrapper.find('[data-testid="estimate-cost-row"]');
    expect(costRow.text()).toContain('價格未知');
    expect(costRow.text()).not.toContain('$0.00');
    expect(wrapper.find('[data-testid="price-unknown-notice"]').text()).toContain('PRICE_UNKNOWN');
  });

  it('掃描疑似檔案絕對不渲染「確認送出」按鈕與預估卡', () => {
    const wrapper = mount(PdfEstimateCard, {
      props: {
        attachment: createScannedAttachment(),
        estimate: createEstimate(),
        actionLabel: '摘要',
        billingMode: 'free',
        keyAlias: 'Gemini 個人',
        modelName: 'gemini-3.5-flash-lite',
      },
    });

    expect(wrapper.find('[data-testid="estimate-scanned-blocked"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="pdf-estimate-card"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="confirm-run-btn"]').exists()).toBe(false);
  });

  it('設定變更 stale=true 時隱藏確認按鈕並顯示「重新計算預估」', async () => {
    const wrapper = mount(PdfEstimateCard, {
      props: {
        attachment: createNormalAttachment(),
        estimate: createEstimate(),
        stale: true,
      },
    });

    expect(wrapper.find('[data-testid="estimate-stale-banner"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="confirm-run-btn"]').exists()).toBe(false);
    const recalcBtn = wrapper.find('[data-testid="recalculate-estimate-btn"]');
    expect(recalcBtn.exists()).toBe(true);
    await recalcBtn.trigger('click');
    expect(wrapper.emitted('recalculate')).toHaveLength(1);
  });

  it('結構化錯誤完整呈現所有 #16 欄位，缺欄顯示「未提供」而不省略', () => {
    const errorPayload: StructuredErrorPayload = {
      code: 'SERVER_ERROR',
      http_status: 502,
      provider: 'anthropic',
      model: null,
      api_key_alias: null,
      message: null,
      upstream_message: null,
      retry_after_seconds: null,
      suspected_windows: [],
      local_estimate: null,
      details: null,
      phase: 'reduce',
      index: 1,
    };

    const wrapper = mount(PdfEstimateCard, {
      props: {
        attachment: createNormalAttachment(),
        estimate: null,
        error: errorPayload,
      },
    });

    const errCard = wrapper.find('[data-testid="structured-error-card"]');
    expect(errCard.exists()).toBe(true);
    const text = errCard.text();
    expect(text).toContain('HTTP 502');
    expect(text).toContain('SERVER_ERROR');
    expect(text).toContain('anthropic');
    expect(text).toContain('reduce（第 1 塊）');
    // 缺欄必須明確渲染「未提供」
    const notProvidedMatches = text.match(/未提供/g) || [];
    expect(notProvidedMatches.length).toBeGreaterThanOrEqual(6);
  });

  it('P3-02：長文件問答顯示「將送出 N 段（第 x、y 頁）」，不顯示段落原文', () => {
    const wrapper = mount(PdfEstimateCard, {
      props: {
        attachment: createNormalAttachment(),
        estimate: createEstimate({
          action_id: 'qa',
          strategy: 'direct',
          chunk_count: 1,
          calls: { map: 0, reduce: 0, total: 1 },
          warnings: [],
          retrieval: {
            used: true,
            passage_count: 3,
            passages: [
              { page_start: 12, page_end: 12, score: 0.88, tokens: 410 },
              { page_start: 12, page_end: 12, score: 0.81, tokens: 400 },
              { page_start: 30, page_end: 31, score: 0.79, tokens: 420 },
            ],
            embedding_model: 'intfloat/multilingual-e5-small',
            index_passages: 140,
          },
        }),
        actionLabel: '問答',
        billingMode: 'free',
        keyAlias: 'Gemini 個人',
        modelName: 'gemini-3.5-flash-lite',
      },
    });

    const notice = wrapper.find('[data-testid="estimate-retrieval-notice"]');
    expect(notice.exists()).toBe(true);
    expect(notice.text()).toContain('將送出 3 段（第 12、30-31 頁）');
    expect(notice.text()).toContain('140 段');
    expect(notice.text()).toContain('intfloat/multilingual-e5-small');
    expect(wrapper.text()).toContain('只送出檢索到的 3 段');
  });

  it('P3-02：一般預估沒有 retrieval 欄位時不顯示檢索說明', () => {
    const wrapper = mount(PdfEstimateCard, {
      props: {
        attachment: createNormalAttachment(),
        estimate: createEstimate(),
        actionLabel: '摘要',
        billingMode: 'free',
        keyAlias: 'Gemini 個人',
        modelName: 'gemini-3.5-flash-lite',
      },
    });
    expect(wrapper.find('[data-testid="estimate-retrieval-notice"]').exists()).toBe(false);
  });
});
