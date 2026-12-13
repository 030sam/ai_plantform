import { describe, it, expect, vi, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import PdfQuickActions from '../pdf/PdfQuickActions.vue';
import SystemStatusBanner from '../SystemStatusBanner.vue';
import type { AttachmentItem, PdfActionItem } from '../../api/attachments';

// D-073：缺少外部相依時，事先在畫面上說明原因與修法

const QA_ACTION: PdfActionItem = {
  id: 'qa',
  label: '問答',
  description: '針對文件內容回答指定問題',
  pattern: 'direct',
  doc_token_limit: 8000,
  retrieval_fallback: true,
  params: [{ name: 'question', type: 'text', label: '問題', required: true, max_length: 500 }],
  cost_note: '單次呼叫；長文件只送出檢索到的段落',
};

const NOT_READY_HINT = '請在專案資料夾執行 setup.bat，選 12「下載 Embedding 模型」';

function attachment(): AttachmentItem {
  return {
    id: 21,
    conversation_id: 3,
    attachment_type: 'pdf',
    original_filename: '長報告.pdf',
    mime_type: 'application/pdf',
    file_size_bytes: 204800,
    analysis: {
      page_count: 60,
      char_count: 55000,
      avg_chars_per_page: 916.7,
      low_text_pages: 0,
      is_scanned_suspected: false,
      scan_note: null,
    },
    created_at: '2026-12-12T08:00:00Z',
  };
}

function okStatus(dbReady: boolean, extra: Record<string, unknown> = {}) {
  return {
    database: dbReady
      ? { ready: true, reason: null, message: null, hint: null }
      : {
          ready: false,
          reason: 'not_running',
          message: '連不到 MySQL 資料庫（127.0.0.1:3306），MySQL 服務可能沒有啟動',
          hint: '按 Win+R 輸入 services.msc，找到 MySQL 開頭的服務按「啟動」',
        },
    embedding: { ready: true, reason: null, hint: null },
    tesseract: { ready: true, reason: null, hint: null },
    ...extra,
  };
}

function jsonResponse(body: unknown, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => body } as unknown as Response;
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

describe('D-073 長文件問答：本機 Embedding 沒準備好時事先提示', () => {
  afterEach(() => vi.restoreAllMocks());

  it('T-73-F01 長文件＋模型未就緒 → 顯示安裝提示（含 setup.bat 選 12），取代一般段落檢索說明', async () => {
    const actions = [{ ...QA_ACTION, retrieval_status: { ready: false, reason: 'model_missing', hint: NOT_READY_HINT } }];
    const wrapper = mount(PdfQuickActions, {
      props: { attachment: attachment(), documentTokens: 48200, actions: actions as PdfActionItem[] },
    });
    await flushPromises();
    const warn = wrapper.find('[data-testid="action-retrieval-not-ready-qa"]');
    expect(warn.exists()).toBe(true);
    expect(warn.text()).toContain('還沒準備好');
    expect(warn.text()).toContain('setup.bat');
    expect(warn.text()).toContain('12');
    expect(wrapper.find('[data-testid="action-retrieval-note-qa"]').exists()).toBe(false);
    // 不停用：使用者裝好模型後可以直接再試
    expect((wrapper.find('[data-testid="param-input-qa-question"]').element as HTMLInputElement).disabled).toBe(false);
  });

  it('T-73-F02 模型就緒或後端沒回狀態 → 維持原本的段落檢索說明', async () => {
    for (const status of [{ ready: true, reason: null, hint: null }, undefined]) {
      const actions = [{ ...QA_ACTION, retrieval_status: status }];
      const wrapper = mount(PdfQuickActions, {
        props: { attachment: attachment(), documentTokens: 48200, actions: actions as PdfActionItem[] },
      });
      await flushPromises();
      expect(wrapper.find('[data-testid="action-retrieval-not-ready-qa"]').exists()).toBe(false);
      expect(wrapper.find('[data-testid="action-retrieval-note-qa"]').exists()).toBe(true);
      wrapper.unmount();
    }
  });

  it('T-73-F03 短文件不需要模型 → 未就緒也不顯示提示', async () => {
    const actions = [{ ...QA_ACTION, retrieval_status: { ready: false, reason: 'model_missing', hint: NOT_READY_HINT } }];
    const wrapper = mount(PdfQuickActions, {
      props: { attachment: attachment(), documentTokens: 1200, actions: actions as PdfActionItem[] },
    });
    await flushPromises();
    expect(wrapper.find('[data-testid="action-retrieval-not-ready-qa"]').exists()).toBe(false);
  });
});

describe('D-073 頂端提示列：資料庫或後端無法使用', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('T-73-F04 資料庫正常 → 不顯示', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(jsonResponse(okStatus(true)));
    const wrapper = mount(SystemStatusBanner);
    await flushPromises();
    expect(wrapper.find('[data-testid="system-status-banner"]').exists()).toBe(false);
    wrapper.unmount();
  });

  it('T-73-F05 資料庫連不上 → 顯示原因與修法；修好後自動重新檢查就消失', async () => {
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse(okStatus(false)))
      .mockResolvedValue(jsonResponse(okStatus(true)));
    const wrapper = mount(SystemStatusBanner, { props: { recheckMs: 20 } });
    await flushPromises();
    const banner = wrapper.find('[data-testid="system-status-banner"]');
    expect(banner.exists()).toBe(true);
    expect(banner.text()).toContain('資料庫無法使用');
    expect(banner.text()).toContain('services.msc');
    expect(fetchMock).toHaveBeenCalledWith('/api/system/status', expect.objectContaining({ method: 'GET' }));

    await wait(80);
    await flushPromises();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(wrapper.find('[data-testid="system-status-banner"]').exists()).toBe(false);
    wrapper.unmount();
  });

  it('T-73-F06 後端沒回應 → 顯示「連不到後端服務」，按重新檢查會再查一次', async () => {
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValue(jsonResponse(okStatus(true)));
    const wrapper = mount(SystemStatusBanner, { props: { recheckMs: 60000 } });
    await flushPromises();
    expect(wrapper.find('[data-testid="system-status-title"]').text()).toContain('連不到後端服務');
    await wrapper.find('[data-testid="system-status-recheck"]').trigger('click');
    await flushPromises();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(wrapper.find('[data-testid="system-status-banner"]').exists()).toBe(false);
    wrapper.unmount();
  });

  it('T-73-F07 舊版後端沒有這個端點（404）→ 不顯示，也不一直重試', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(jsonResponse({ detail: 'Not Found' }, 404));
    const wrapper = mount(SystemStatusBanner, { props: { recheckMs: 20 } });
    await flushPromises();
    expect(wrapper.find('[data-testid="system-status-banner"]').exists()).toBe(false);
    await wait(80);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    wrapper.unmount();
  });
});
