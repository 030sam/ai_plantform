/**
 * 第三階段模組 C：掃描檔 OCR 前端測試（P3-12，D-042）
 * - 一律以 fetch 替身模擬後端，不連線任何服務。
 * - 檢查：Tesseract 直接執行、未就緒提示與重新檢查、視覺模型先預估再確認（帶 estimate_digest）、
 *   中止、失敗時保存部分頁面、上傳區整合與「含 OCR 文字」提示。
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import PdfOcrPanel from '../pdf/PdfOcrPanel.vue';
import PdfUploadZone from '../pdf/PdfUploadZone.vue';
import PdfEstimateCard from '../pdf/PdfEstimateCard.vue';
import type { AttachmentAnalysis, AttachmentItem, EstimateResponse } from '../../api/attachments';

const SCANNED_ANALYSIS: AttachmentAnalysis = {
  page_count: 4,
  char_count: 55,
  avg_chars_per_page: 13.8,
  low_text_pages: 3,
  is_scanned_suspected: true,
  scan_note: '3／4 頁幾乎沒有文字，可能是掃描檔；可先執行 OCR 文字辨識',
  ocr_candidate_pages: 3,
  ocr_done_pages: 0,
  ocr_engine: null,
};

const DONE_ANALYSIS: AttachmentAnalysis = {
  page_count: 4,
  char_count: 307,
  avg_chars_per_page: 76.8,
  low_text_pages: 0,
  is_scanned_suspected: false,
  scan_note: null,
  ocr_candidate_pages: 0,
  ocr_done_pages: 3,
  ocr_engine: 'tesseract',
};

function createScanned(overrides: Partial<AttachmentItem> = {}): AttachmentItem {
  return {
    id: 8,
    conversation_id: 3,
    attachment_type: 'pdf',
    original_filename: '掃描公文.pdf',
    mime_type: 'application/pdf',
    file_size_bytes: 204800,
    analysis: { ...SCANNED_ANALYSIS },
    created_at: '2026-11-29T08:00:00Z',
    ...overrides,
  };
}

function tesseractStatus(ready: boolean) {
  return {
    engines: ['tesseract', 'vision'],
    default_engine: 'tesseract',
    tesseract: {
      engine: 'tesseract',
      ready,
      reason: ready ? null : 'not_installed',
      path: ready ? 'C:\\Program Files\\Tesseract-OCR\\tesseract.exe' : null,
      version: ready ? 'tesseract v5.4.0' : null,
      langs: ready ? ['chi_tra', 'eng'] : [],
      required_langs: ['chi_tra', 'eng'],
      missing_langs: [],
      hint: ready ? null : '尚未安裝 Tesseract OCR。請依 docs/guides/ocr-setup-windows.md 安裝',
    },
    max_pages: 50,
    langs: 'chi_tra+eng',
  };
}

function tesseractEstimate() {
  return {
    engine: 'tesseract',
    pages: [2, 3, 4],
    page_count: 3,
    estimated_seconds: 12,
    tesseract: tesseractStatus(true).tesseract,
    vision: null,
    requires_confirmation: false,
    warnings: [],
    estimate_digest: 'sha256:tess',
  };
}

function visionEstimate(model = 'gemini-3.5-flash-lite') {
  return {
    engine: 'vision',
    pages: [2, 3, 4],
    page_count: 3,
    estimated_seconds: 24,
    tesseract: tesseractStatus(false).tesseract,
    vision: {
      model,
      provider: 'gemini',
      api_key_alias: 'Gemini 個人',
      calls: 3,
      tokens: { input_low: 2700, input_high: 5400, output_low: 1350, output_high: 4500, is_estimated: true },
      cost: { usd_low: 0, usd_high: 0, reason: null },
      dpi: 150,
    },
    requires_confirmation: true,
    warnings: ['OCR_IMAGES_SENT', 'FREE_TIER_DATA_POLICY'],
    estimate_digest: `sha256:vision-${model}`,
  };
}

function sse(events: Array<[string, unknown]>): string {
  return events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join('');
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function sseResponse(text: string): Response {
  return new Response(text, { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
}

const DONE_STREAM = sse([
  ['meta', { engine: 'tesseract', total: 3, pages: [2, 3, 4] }],
  ['progress', { index: 1, total: 3, page: 2, status: 'start' }],
  ['progress', { index: 1, total: 3, page: 2, status: 'done', chars: 84, confidence: 85 }],
  ['progress', { index: 2, total: 3, page: 3, status: 'start' }],
  ['progress', { index: 2, total: 3, page: 3, status: 'done', chars: 84, confidence: 85 }],
  ['progress', { index: 3, total: 3, page: 4, status: 'start' }],
  ['progress', { index: 3, total: 3, page: 4, status: 'done', chars: 84, confidence: 85 }],
  [
    'done',
    {
      engine: 'tesseract',
      analysis: DONE_ANALYSIS,
      ocr: { engine: 'tesseract', model: null, pages: [2, 3, 4], failed_pages: [], avg_confidence: 85 },
    },
  ],
]);

async function waitUntil(cond: () => boolean, tries = 60) {
  for (let i = 0; i < tries && !cond(); i++) {
    await flushPromises();
  }
}

type FetchCall = { url: string; method: string; body: any };

function installFetch(handler: (url: string, init: RequestInit | undefined) => Response | Promise<Response>) {
  const calls: FetchCall[] = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input);
    calls.push({ url, method: init?.method || 'GET', body: init?.body ? JSON.parse(String(init.body)) : null });
    return handler(url, init);
  });
  return calls;
}

describe('PdfOcrPanel 掃描檔 OCR 面板', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('Tesseract 就緒：按「開始 OCR」直接執行（不需確認費用），完成後回傳新的分析結果', async () => {
    const calls = installFetch((url) => {
      if (url === '/api/ocr/status') return json(tesseractStatus(true));
      if (url === '/api/attachments/8/ocr/estimate') return json(tesseractEstimate());
      if (url === '/api/attachments/8/ocr') return sseResponse(DONE_STREAM);
      return json({}, 404);
    });

    const wrapper = mount(PdfOcrPanel, { props: { attachment: createScanned() } });
    await flushPromises();

    expect(wrapper.text()).toContain('共 3 頁需要辨識');
    expect(wrapper.find('[data-testid="ocr-tesseract-ready"]').text()).toContain('tesseract v5.4.0');
    const startBtn = wrapper.find('[data-testid="ocr-start-btn"]');
    expect(startBtn.text()).toContain('開始 OCR');
    expect((startBtn.element as HTMLButtonElement).disabled).toBe(false);

    await startBtn.trigger('click');
    await waitUntil(() => Boolean(wrapper.emitted('done')));

    const runCall = calls.find((c) => c.url === '/api/attachments/8/ocr');
    expect(runCall?.method).toBe('POST');
    expect(runCall?.body).toEqual({ engine: 'tesseract' });
    expect(runCall?.body.estimate_digest).toBeUndefined();
    expect(calls.find((c) => c.url === '/api/attachments/8/ocr/estimate')?.body).toEqual({ engine: 'tesseract' });

    const done = wrapper.emitted('done')![0][0] as { analysis: AttachmentAnalysis };
    expect(done.analysis.ocr_done_pages).toBe(3);
    expect(done.analysis.is_scanned_suspected).toBe(false);
    expect(wrapper.emitted('running')).toEqual([[true], [false]]);
    expect(wrapper.find('[data-testid="ocr-error"]').exists()).toBe(false);
  });

  it('Tesseract 未安裝：顯示安裝指引、停用開始按鈕，「重新檢查」略過快取', async () => {
    let ready = false;
    const calls = installFetch((url) => {
      if (url.startsWith('/api/ocr/status')) return json(tesseractStatus(ready));
      return json({}, 404);
    });

    const wrapper = mount(PdfOcrPanel, { props: { attachment: createScanned() } });
    await flushPromises();

    const notReady = wrapper.find('[data-testid="ocr-tesseract-not-ready"]');
    expect(notReady.exists()).toBe(true);
    expect(notReady.text()).toContain('ocr-setup-windows.md');
    expect((wrapper.find('[data-testid="ocr-start-btn"]').element as HTMLButtonElement).disabled).toBe(true);

    ready = true;
    await wrapper.find('[data-testid="ocr-recheck-btn"]').trigger('click');
    await flushPromises();
    expect(calls.some((c) => c.url === '/api/ocr/status?refresh=true')).toBe(true);
    expect(wrapper.find('[data-testid="ocr-tesseract-ready"]').exists()).toBe(true);
    expect((wrapper.find('[data-testid="ocr-start-btn"]').element as HTMLButtonElement).disabled).toBe(false);
  });

  it('視覺模型：先預估並顯示費用與「圖片會送到供應商」提醒，按「確認送出」才執行並帶 estimate_digest', async () => {
    const visionDone = sse([
      ['meta', { engine: 'vision', total: 3, pages: [2, 3, 4] }],
      ['progress', { index: 1, total: 3, page: 2, status: 'done', chars: 90 }],
      ['progress', { index: 2, total: 3, page: 3, status: 'done', chars: 90 }],
      ['progress', { index: 3, total: 3, page: 4, status: 'done', chars: 90 }],
      [
        'done',
        {
          engine: 'vision',
          analysis: { ...DONE_ANALYSIS, ocr_engine: 'vision' },
          ocr: { engine: 'vision', model: 'gemini-3.5-flash-lite', pages: [2, 3, 4], failed_pages: [], avg_confidence: null },
        },
      ],
    ]);
    const calls = installFetch((url, init) => {
      if (url === '/api/ocr/status') return json(tesseractStatus(false));
      if (url === '/api/attachments/8/ocr/estimate') {
        const body = JSON.parse(String(init?.body));
        return json(visionEstimate(body.model));
      }
      if (url === '/api/attachments/8/ocr') return sseResponse(visionDone);
      return json({}, 404);
    });

    const wrapper = mount(PdfOcrPanel, {
      props: { attachment: createScanned(), apiKeyId: 5, model: 'gemini-3.5-flash-lite', keyAlias: 'Gemini 個人' },
    });
    await flushPromises();

    await wrapper.find('[data-testid="ocr-engine-vision"]').setValue(true);
    expect(wrapper.find('[data-testid="ocr-vision-target"]').text()).toContain('gemini-3.5-flash-lite');
    const startBtn = wrapper.find('[data-testid="ocr-start-btn"]');
    expect(startBtn.text()).toContain('預估視覺模型 OCR 費用');

    await startBtn.trigger('click');
    await flushPromises();

    expect(calls.find((c) => c.url === '/api/attachments/8/ocr/estimate')?.body).toEqual({
      engine: 'vision',
      api_key_id: 5,
      model: 'gemini-3.5-flash-lite',
    });
    // 預估後還沒有送出
    expect(calls.some((c) => c.url === '/api/attachments/8/ocr')).toBe(false);
    const card = wrapper.find('[data-testid="ocr-vision-estimate"]');
    expect(card.exists()).toBe(true);
    expect(wrapper.find('[data-testid="ocr-estimate-calls"]').text()).toContain('3 次');
    expect(wrapper.find('[data-testid="ocr-estimate-cost"]').text()).toContain('免費金鑰');
    expect(wrapper.find('[data-testid="ocr-warning-OCR_IMAGES_SENT"]').text()).toContain('圖片');
    expect(wrapper.find('[data-testid="ocr-warning-FREE_TIER_DATA_POLICY"]').exists()).toBe(true);

    await wrapper.find('[data-testid="ocr-confirm-btn"]').trigger('click');
    await waitUntil(() => Boolean(wrapper.emitted('done')));

    const runCall = calls.find((c) => c.url === '/api/attachments/8/ocr');
    expect(runCall?.body).toEqual({
      engine: 'vision',
      api_key_id: 5,
      model: 'gemini-3.5-flash-lite',
      estimate_digest: 'sha256:vision-gemini-3.5-flash-lite',
    });
    const done = wrapper.emitted('done')![0][0] as { analysis: AttachmentAnalysis };
    expect(done.analysis.ocr_engine).toBe('vision');
  });

  it('視覺模型預估後改選模型：舊預估失效，必須重新預估；沒選模型時不能開始', async () => {
    const calls = installFetch((url, init) => {
      if (url === '/api/ocr/status') return json(tesseractStatus(true));
      if (url === '/api/attachments/8/ocr/estimate') return json(visionEstimate(JSON.parse(String(init?.body)).model));
      return json({}, 404);
    });

    const wrapper = mount(PdfOcrPanel, {
      props: { attachment: createScanned(), apiKeyId: 5, model: 'gemini-3.5-flash-lite' },
    });
    await flushPromises();
    await wrapper.find('[data-testid="ocr-engine-vision"]').setValue(true);
    await wrapper.find('[data-testid="ocr-start-btn"]').trigger('click');
    await flushPromises();
    expect(wrapper.find('[data-testid="ocr-vision-estimate"]').exists()).toBe(true);

    await wrapper.setProps({ model: 'gemini-2.5-flash' });
    await flushPromises();
    expect(wrapper.find('[data-testid="ocr-vision-estimate"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="ocr-start-btn"]').exists()).toBe(true);
    expect(calls.some((c) => c.url === '/api/attachments/8/ocr')).toBe(false);

    await wrapper.setProps({ model: null });
    await flushPromises();
    expect(wrapper.find('[data-testid="ocr-vision-missing"]').exists()).toBe(true);
    expect((wrapper.find('[data-testid="ocr-start-btn"]').element as HTMLButtonElement).disabled).toBe(true);
  });

  it('執行中可以中止：Tesseract 中止不寫回任何結果', async () => {
    installFetch((url, init) => {
      if (url === '/api/ocr/status') return json(tesseractStatus(true));
      if (url === '/api/attachments/8/ocr/estimate') return json(tesseractEstimate());
      if (url === '/api/attachments/8/ocr') {
        return new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')));
        });
      }
      return json({}, 404);
    });

    const wrapper = mount(PdfOcrPanel, { props: { attachment: createScanned() } });
    await flushPromises();
    await wrapper.find('[data-testid="ocr-start-btn"]').trigger('click');
    await flushPromises();

    expect(wrapper.find('[data-testid="ocr-progress"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="ocr-progress"]').text()).toContain('0 / 3 頁');
    await wrapper.find('[data-testid="ocr-abort-btn"]').trigger('click');
    await waitUntil(() => (wrapper.emitted('running') || []).length >= 2);

    expect(wrapper.find('[data-testid="ocr-progress"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="ocr-result-note"]').text()).toContain('沒有寫回任何結果');
    expect(wrapper.emitted('done')).toBeUndefined();
    expect(wrapper.emitted('running')).toEqual([[true], [false]]);
  });

  it('視覺模型第 3 頁失敗：顯示錯誤並保留已完成的頁面，通知上層重新載入', async () => {
    const errorStream = sse([
      ['meta', { engine: 'vision', total: 3, pages: [2, 3, 4] }],
      ['progress', { index: 1, total: 3, page: 2, status: 'done', chars: 90 }],
      ['progress', { index: 2, total: 3, page: 3, status: 'start' }],
      [
        'error',
        {
          error: { code: 'RATE_LIMITED', http_status: 429, message: '上游請求受限', retry_after_seconds: 25, phase: 'ocr', index: 2 },
          page: 3,
          saved_pages: 1,
        },
      ],
    ]);
    installFetch((url) => {
      if (url === '/api/ocr/status') return json(tesseractStatus(true));
      if (url === '/api/attachments/8/ocr/estimate') return json(visionEstimate());
      if (url === '/api/attachments/8/ocr') return sseResponse(errorStream);
      return json({}, 404);
    });

    const wrapper = mount(PdfOcrPanel, {
      props: { attachment: createScanned(), apiKeyId: 5, model: 'gemini-3.5-flash-lite' },
    });
    await flushPromises();
    await wrapper.find('[data-testid="ocr-engine-vision"]').setValue(true);
    await wrapper.find('[data-testid="ocr-start-btn"]').trigger('click');
    await flushPromises();
    await wrapper.find('[data-testid="ocr-confirm-btn"]').trigger('click');
    await waitUntil(() => Boolean(wrapper.emitted('partial-saved')));

    const err = wrapper.find('[data-testid="ocr-error"]');
    expect(err.exists()).toBe(true);
    expect(err.text()).toContain('RATE_LIMITED');
    expect(wrapper.find('[data-testid="ocr-result-note"]').text()).toContain('已完成的 1 頁已保存');
    expect(wrapper.emitted('partial-saved')).toEqual([[1]]);
    expect(wrapper.emitted('done')).toBeUndefined();
  });

  it('預估失敗（例如模型不能看圖）顯示錯誤標題與說明', async () => {
    installFetch((url) => {
      if (url === '/api/ocr/status') return json(tesseractStatus(true));
      if (url === '/api/attachments/8/ocr/estimate') {
        return json(
          {
            detail: {
              error: {
                code: 'OCR_MODEL_NO_VISION',
                http_status: 422,
                message: '模型 gemma-4-31b 未標記為可看圖',
                details: { model: 'gemma-4-31b' },
              },
            },
          },
          422
        );
      }
      return json({}, 404);
    });

    const wrapper = mount(PdfOcrPanel, {
      props: { attachment: createScanned(), apiKeyId: 5, model: 'gemma-4-31b' },
    });
    await flushPromises();
    await wrapper.find('[data-testid="ocr-engine-vision"]').setValue(true);
    await wrapper.find('[data-testid="ocr-start-btn"]').trigger('click');
    await flushPromises();

    const err = wrapper.find('[data-testid="ocr-error"]');
    expect(err.text()).toContain('模型無法看圖');
    expect(err.text()).toContain('OCR_MODEL_NO_VISION');
  });
});

describe('PdfUploadZone／PdfEstimateCard 的 OCR 整合', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('掃描檔提示卡內顯示 OCR 面板；完成後更新附件分析並發出 ocr-updated', async () => {
    installFetch((url) => {
      if (url === '/api/ocr/status') return json(tesseractStatus(true));
      if (url === '/api/attachments/8/ocr/estimate') return json(tesseractEstimate());
      if (url === '/api/attachments/8/ocr') return sseResponse(DONE_STREAM);
      return json([], 200);
    });

    const wrapper = mount(PdfUploadZone, {
      props: { conversationId: 3, attachments: [createScanned()], selectedAttachmentId: 8 },
    });
    await flushPromises();

    const box = wrapper.find('[data-testid="scanned-warning-box"]');
    expect(box.text()).toContain('請先執行 OCR 文字辨識');
    expect(box.find('[data-testid="ocr-panel"]').exists()).toBe(true);

    await wrapper.find('[data-testid="ocr-start-btn"]').trigger('click');
    await waitUntil(() => Boolean(wrapper.emitted('ocr-updated')));

    const updated = wrapper.emitted('ocr-updated')![0][0] as AttachmentItem;
    expect(updated.id).toBe(8);
    expect(updated.analysis.ocr_done_pages).toBe(3);
    const lists = wrapper.emitted('update:attachments')!;
    const lastList = lists[lists.length - 1][0] as AttachmentItem[];
    expect(lastList[0].analysis.is_scanned_suspected).toBe(false);
    expect(wrapper.emitted('ocr-running')).toEqual([[true], [false]]);

    // 上層以新資料更新後：掃描卡消失，顯示「含 OCR 文字」提示與徽章
    await wrapper.setProps({ attachments: [updated] });
    expect(wrapper.find('[data-testid="scanned-warning-box"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="ocr-text-notice"]').text()).toContain('3 頁 OCR 文字');
    expect(wrapper.find('[data-testid="ocr-text-notice"]').text()).toContain('可能有辨識錯誤');
    expect(wrapper.find('[data-testid="ocr-badge-8"]').text()).toContain('含 OCR 文字');
  });

  it('沒有可 OCR 的頁面（例如已做過 OCR 仍太少）時不顯示 OCR 面板', async () => {
    installFetch(() => json([], 200));
    const wrapper = mount(PdfUploadZone, {
      props: {
        conversationId: 3,
        attachments: [
          createScanned({
            analysis: {
              ...SCANNED_ANALYSIS,
              ocr_candidate_pages: 0,
              ocr_done_pages: 3,
              scan_note: '已對 3 頁執行 OCR，但文字仍然過少（3／4 頁幾乎沒有文字），無法送出模型處理',
            },
          }),
        ],
        selectedAttachmentId: 8,
      },
    });
    await flushPromises();
    const box = wrapper.find('[data-testid="scanned-warning-box"]');
    expect(box.text()).toContain('已對 3 頁執行 OCR');
    expect(box.text()).toContain('OCR 後文字仍然過少');
    expect(wrapper.find('[data-testid="ocr-panel"]').exists()).toBe(false);
  });

  it('預估卡在文件含 OCR 文字時提醒可能有辨識錯誤', () => {
    const estimate = {
      action_id: 'summary',
      strategy: 'direct',
      chunk_count: 1,
      calls: { map: 0, reduce: 0, total: 1 },
      tokens: { document: 300, input_low: 400, input_high: 500, output_low: 100, output_high: 300, is_estimated: true },
      cost: { usd_low: 0, usd_high: 0, reason: null },
      rate_limit_hint: { source: 'reference', confidence: 'verified', rpm: 15, rpd: 500, note: '本機估算' },
      requires_confirmation: true,
      warnings: [],
      estimate_digest: 'sha256:abc',
    } as unknown as EstimateResponse;
    const wrapper = mount(PdfEstimateCard, {
      props: {
        attachment: createScanned({ analysis: { ...DONE_ANALYSIS } }),
        estimate,
        actionLabel: '摘要',
        billingMode: 'free',
        keyAlias: 'Gemini 個人',
        modelName: 'gemini-3.5-flash-lite',
      },
    });
    expect(wrapper.find('[data-testid="estimate-ocr-note"]').text()).toContain('含 OCR 文字（3 頁）');
  });
});
