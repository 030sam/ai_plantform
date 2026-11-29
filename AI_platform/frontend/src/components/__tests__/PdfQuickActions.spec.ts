import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import PdfQuickActions from '../pdf/PdfQuickActions.vue';
import type { AttachmentItem, PdfActionItem } from '../../api/attachments';

const MOCK_ACTIONS: PdfActionItem[] = [
  {
    id: 'summary',
    label: '摘要',
    description: '把整份文件濃縮成總覽、重點與出處頁碼',
    pattern: 'map_reduce',
    params: [],
    cost_note: '呼叫次數 = 塊數 + 1',
  },
  {
    id: 'key_points',
    label: '重點結論',
    description: '條列關鍵主張與結論',
    pattern: 'map_reduce',
    params: [],
    cost_note: '呼叫次數 = 塊數 + 1',
  },
  {
    id: 'action_items',
    label: '行動項目',
    description: '抽取待辦、負責人與期限',
    pattern: 'map_reduce',
    params: [],
    cost_note: '呼叫次數 = 塊數 + 1',
  },
  {
    id: 'translate',
    label: '翻譯',
    description: '完整翻譯全文',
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
    cost_note: '輸出量與原文相近，費用明顯較高',
  },
  {
    id: 'classify',
    label: '分類關鍵字',
    description: '判斷文件類型與主題關鍵字',
    pattern: 'direct',
    doc_token_limit: 100000,
    params: [],
    cost_note: '單次呼叫（只讀前段）',
  },
  {
    id: 'qa',
    label: '問答',
    description: '針對文件內容提問（僅限短文件）',
    pattern: 'direct',
    doc_token_limit: 8000,
    params: [
      {
        name: 'question',
        type: 'text',
        label: '問題',
        required: true,
        max_length: 500,
      },
    ],
    cost_note: '僅限短文件',
  },
  {
    id: 'custom',
    label: '自訂指令',
    description: '輸入自訂處理指令',
    pattern: 'map_reduce',
    params: [
      {
        name: 'instruction',
        type: 'text',
        label: '自訂指令',
        required: true,
        max_length: 500,
      },
    ],
    cost_note: '依指令執行分析',
  },
];

function createAttachment(overrides: Partial<AttachmentItem> = {}): AttachmentItem {
  return {
    id: 7,
    conversation_id: 3,
    attachment_type: 'pdf',
    original_filename: '短文件.pdf',
    mime_type: 'application/pdf',
    file_size_bytes: 102400,
    analysis: {
      page_count: 5,
      char_count: 2500,
      avg_chars_per_page: 500,
      low_text_pages: 0,
      is_scanned_suspected: false,
      scan_note: null,
    },
    created_at: '2026-11-26T08:00:00Z',
    ...overrides,
  };
}

describe('PdfQuickActions.vue', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('從 GET /api/pdf-actions 動態載入全部 7 項快速功能卡片並支援動態預估次數', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ actions: MOCK_ACTIONS }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    );

    const wrapper = mount(PdfQuickActions, {
      props: {
        attachment: createAttachment(),
        estimatesByAction: {
          summary: { calls: 4 },
        },
      },
    });
    await flushPromises();

    expect(fetchMock).toHaveBeenCalledWith('/api/pdf-actions', expect.objectContaining({ method: 'GET' }));
    for (const act of MOCK_ACTIONS) {
      expect(wrapper.find(`[data-testid="action-card-${act.id}"]`).exists()).toBe(true);
    }
    expect(wrapper.find('[data-testid="action-card-summary"]').text()).toContain('約 4 次呼叫');

    await wrapper.find('[data-testid="action-btn-summary"]').trigger('click');
    const emitted = wrapper.emitted('select-action');
    expect(emitted).toHaveLength(1);
    expect(emitted![0][0]).toMatchObject({
      action: expect.objectContaining({ id: 'summary' }),
      params: {},
    });
  });

  it('翻譯卡片使用白名單下拉選單、顯示輸出量大警示並回傳 target_language', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ actions: MOCK_ACTIONS }), { status: 200 })
    );

    const wrapper = mount(PdfQuickActions, {
      props: {
        attachment: createAttachment(),
        selectedActionId: 'translate',
      },
    });
    await flushPromises();

    const translateCard = wrapper.find('[data-testid="action-card-translate"]');
    expect(translateCard.text()).toContain('全文翻譯輸出量大');

    const selectEl = wrapper.find('[data-testid="param-select-translate-target_language"]');
    expect(selectEl.exists()).toBe(true);
    const options = selectEl.findAll('option').map((o) => o.text());
    expect(options).toEqual(['繁體中文', 'English', '日本語']);

    await selectEl.setValue('English');
    expect(wrapper.emitted('params-change')?.[0][0]).toEqual({
      actionId: 'translate',
      params: { target_language: 'English' },
    });
    expect(wrapper.emitted('select-action')?.[0][0]).toMatchObject({
      action: expect.objectContaining({ id: 'translate' }),
      params: { target_language: 'English' },
    });
  });

  it('問答與自訂指令驗證 500 字上限與必填，超長顯示錯誤且不送出', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ actions: MOCK_ACTIONS }), { status: 200 })
    );

    const wrapper = mount(PdfQuickActions, {
      props: {
        attachment: createAttachment(),
      },
    });
    await flushPromises();

    const qaInput = wrapper.find('[data-testid="param-input-qa-question"]');
    const qaSubmit = wrapper.find('[data-testid="submit-param-qa"]');

    // 空白時送出鈕 disabled
    expect((qaSubmit.element as HTMLButtonElement).disabled).toBe(true);

    // 超過 500 字時顯示錯誤且攔截送出
    await qaInput.setValue('字'.repeat(501));
    expect(wrapper.find('[data-testid="char-count-qa"]').text()).toContain('501 / 500 字');
    expect(wrapper.find('[data-testid="param-error-qa"]').text()).toContain('不可超過 500 字');

    await qaSubmit.trigger('click');
    expect(wrapper.emitted('select-action')).toBeUndefined();

    // 合法輸入後可送出
    await qaInput.setValue('請整理第 2 頁結論');
    expect(wrapper.find('[data-testid="param-error-qa"]').exists()).toBe(false);
    await qaSubmit.trigger('click');
    expect(wrapper.emitted('select-action')).toHaveLength(1);
    expect(wrapper.emitted('select-action')![0][0]).toMatchObject({
      action: expect.objectContaining({ id: 'qa' }),
      params: { question: '請整理第 2 頁結論' },
    });
  });

  it('掃描疑似檔案時整排快速功能卡片與表單控制項全部停用', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ actions: MOCK_ACTIONS }), { status: 200 })
    );

    const scannedAttachment = createAttachment({
      id: 9,
      original_filename: '掃描件.pdf',
      analysis: {
        page_count: 20,
        char_count: 100,
        avg_chars_per_page: 5,
        low_text_pages: 20,
        is_scanned_suspected: true,
        scan_note: '20／20 頁幾乎沒有文字，可能是掃描檔；本系統不支援 OCR',
      },
    });

    const wrapper = mount(PdfQuickActions, {
      props: {
        attachment: scannedAttachment,
      },
    });
    await flushPromises();

    expect(wrapper.text()).toContain('已停用 — 掃描疑似檔案無法執行');
    for (const act of MOCK_ACTIONS) {
      const btn = wrapper.find(`[data-testid="action-btn-${act.id}"]`);
      expect((btn.element as HTMLButtonElement).disabled).toBe(true);
      await btn.trigger('click');
    }

    const translateSelect = wrapper.find('[data-testid="param-select-translate-target_language"]');
    const qaInput = wrapper.find('[data-testid="param-input-qa-question"]');
    const customInput = wrapper.find('[data-testid="param-input-custom-instruction"]');
    expect((translateSelect.element as HTMLSelectElement).disabled).toBe(true);
    expect((qaInput.element as HTMLInputElement).disabled).toBe(true);
    expect((customInput.element as HTMLInputElement).disabled).toBe(true);
    expect(wrapper.emitted('select-action')).toBeUndefined();
  });

  it('qa 在長文件時停用並顯示原因「文件過長，目前只支援短文件問答」，其餘功能仍可用', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ actions: MOCK_ACTIONS }), { status: 200 })
    );

    const longAttachment = createAttachment({
      id: 10,
      original_filename: '長報告.pdf',
      analysis: {
        page_count: 60,
        char_count: 55000,
        avg_chars_per_page: 916.7,
        low_text_pages: 0,
        is_scanned_suspected: false,
        scan_note: null,
      },
    });

    const wrapper = mount(PdfQuickActions, {
      props: {
        attachment: longAttachment,
        documentTokens: 48200,
      },
    });
    await flushPromises();

    const qaBtn = wrapper.find('[data-testid="action-btn-qa"]');
    const qaInput = wrapper.find('[data-testid="param-input-qa-question"]');
    const qaReason = wrapper.find('[data-testid="action-disabled-reason-qa"]');

    expect((qaBtn.element as HTMLButtonElement).disabled).toBe(true);
    expect((qaInput.element as HTMLInputElement).disabled).toBe(true);
    expect(qaReason.exists()).toBe(true);
    expect(qaReason.text()).toContain('文件過長，目前只支援短文件問答');

    // 其他功能（例如 summary）仍可正常點擊
    const summaryBtn = wrapper.find('[data-testid="action-btn-summary"]');
    expect((summaryBtn.element as HTMLButtonElement).disabled).toBe(false);
    await summaryBtn.trigger('click');
    expect(wrapper.emitted('select-action')).toHaveLength(1);
  });

  it('P3-02：qa 帶 retrieval_fallback 時長文件仍可提問，並說明只送出相關段落', async () => {
    const actions = MOCK_ACTIONS.map((a) =>
      a.id === 'qa' ? { ...a, retrieval_fallback: true, cost_note: '單次呼叫；長文件只送出檢索到的段落' } : a
    );
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ actions }), { status: 200 })
    );

    const longAttachment = createAttachment({
      id: 11,
      original_filename: '長報告.pdf',
      analysis: {
        page_count: 60,
        char_count: 55000,
        avg_chars_per_page: 916.7,
        low_text_pages: 0,
        is_scanned_suspected: false,
        scan_note: null,
      },
    });

    const wrapper = mount(PdfQuickActions, {
      props: { attachment: longAttachment, documentTokens: 48200 },
    });
    await flushPromises();

    const qaBtn = wrapper.find('[data-testid="action-btn-qa"]');
    const qaInput = wrapper.find('[data-testid="param-input-qa-question"]');
    expect((qaBtn.element as HTMLButtonElement).disabled).toBe(false);
    expect((qaInput.element as HTMLInputElement).disabled).toBe(false);
    expect(wrapper.find('[data-testid="action-disabled-reason-qa"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="action-retrieval-badge-qa"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="action-retrieval-note-qa"]').text()).toContain('最相關的段落');

    await qaInput.setValue('第 12 頁的預算是多少？');
    await wrapper.find('[data-testid="submit-param-qa"]').trigger('click');
    const emitted = wrapper.emitted('select-action');
    expect(emitted).toHaveLength(1);
    expect(emitted![0][0]).toMatchObject({ params: { question: '第 12 頁的預算是多少？' } });
  });

  it('P3-02：短文件問答不顯示段落檢索說明', async () => {
    const actions = MOCK_ACTIONS.map((a) => (a.id === 'qa' ? { ...a, retrieval_fallback: true } : a));
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ actions }), { status: 200 })
    );
    const wrapper = mount(PdfQuickActions, {
      props: { attachment: createAttachment({ id: 12 }), documentTokens: 1200 },
    });
    await flushPromises();
    expect((wrapper.find('[data-testid="action-btn-qa"]').element as HTMLButtonElement).disabled).toBe(false);
    expect(wrapper.find('[data-testid="action-retrieval-note-qa"]').exists()).toBe(false);
  });
});
