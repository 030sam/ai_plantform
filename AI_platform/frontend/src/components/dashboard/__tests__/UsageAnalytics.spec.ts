/**
 * P3-07 / P3-08：用量分析分頁（第三階段模組 B）前端測試。
 * Chart.js 需要 canvas，jsdom 不支援，因此以 vi.mock 取代並檢查傳入的資料。
 */
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';

const chartInstances = vi.hoisted(() => [] as Array<{ config: any; destroy: () => void }>);

vi.mock('chart.js', () => {
  class FakeChart {
    static register = vi.fn();
    config: any;
    destroy = vi.fn();
    constructor(_el: unknown, config: any) {
      this.config = config;
      chartInstances.push(this as any);
    }
  }
  return { Chart: FakeChart, registerables: [] };
});

import UsageAnalytics from '../UsageAnalytics.vue';
import DashboardView from '../../../views/DashboardView.vue';

// jsdom 沒有實作 canvas：讓 getContext 直接回 null，斜線紋理會退回淡色，
// 避免 stderr 出現 "Not implemented: HTMLCanvasElement.prototype.getContext" 雜訊（不影響斷言）
Object.defineProperty(HTMLCanvasElement.prototype, 'getContext', {
  value: () => null,
  configurable: true,
  writable: true,
});

function bucket(over: Record<string, unknown> = {}) {
  return {
    calls: 0, success: 0, failed: 0, aborted: 0, rate_limited: 0,
    input_tokens: 0, output_tokens: 0, total_tokens: 0,
    estimated_tokens: 0, actual_tokens: 0, cost_usd: 0,
    unknown_cost_calls: 0, avg_latency_ms: null,
    ...over,
  };
}

const sampleReport = {
  timezone: 'Asia/Taipei',
  range: { range: '7d', start: '2026-11-23', end: '2026-11-29', group_by: 'day' },
  cost_is_estimated: true,
  totals: bucket({
    calls: 6, success: 4, failed: 1, aborted: 1, rate_limited: 1,
    input_tokens: 1950, output_tokens: 420, total_tokens: 2370,
    estimated_tokens: 1280, actual_tokens: 1090, cost_usd: 0.012,
    unknown_cost_calls: 2, avg_latency_ms: 300,
  }),
  series: [
    { period: '2026-11-28', ...bucket({ calls: 1, aborted: 1, total_tokens: 1200, estimated_tokens: 1200, cost_usd: 0.012 }) },
    { period: '2026-11-29', ...bucket({ calls: 2, success: 1, failed: 1, total_tokens: 160, actual_tokens: 160 }) },
  ],
  by_key: [
    { api_key_id: 2, alias: '實驗室 Claude', key_last4: '9876', provider: 'anthropic', billing_mode: 'paid', is_deleted: false,
      ...bucket({ calls: 2, total_tokens: 1800, estimated_tokens: 1200, cost_usd: 0.012, unknown_cost_calls: 1 }) },
    { api_key_id: 3, alias: '舊的金鑰', key_last4: '5555', provider: 'gemini', billing_mode: 'free', is_deleted: true,
      ...bucket({ calls: 1, total_tokens: 330 }) },
  ],
  by_model: [
    { model: 'claude-sonnet-5-5', ...bucket({ calls: 2, total_tokens: 1800 }) },
  ],
  filter_options: {
    keys: [
      { api_key_id: 2, alias: '實驗室 Claude', key_last4: '9876', provider: 'anthropic', billing_mode: 'paid', is_deleted: false },
      { api_key_id: 3, alias: '舊的金鑰', key_last4: '5555', provider: 'gemini', billing_mode: 'free', is_deleted: true },
    ],
    models: ['claude-sonnet-5-5', 'gemini-2.5-flash'],
  },
};

function okJson(body: unknown) {
  return { ok: true, status: 200, json: async () => body };
}

describe('UsageAnalytics.vue (P3-07)', () => {
  beforeEach(() => {
    chartInstances.length = 0;
    vi.restoreAllMocks();
  });

  it('載入後顯示總覽數字、預估標示、單價未知提示與趨勢圖資料', async () => {
    const fetchMock = vi.fn().mockResolvedValue(okJson(sampleReport));
    vi.stubGlobal('fetch', fetchMock);

    const wrapper = mount(UsageAnalytics);
    await flushPromises();

    expect(fetchMock).toHaveBeenCalledWith('/api/dashboard/usage?range=7d&group_by=day');
    expect(wrapper.find('[data-testid="tile-calls"]').text()).toBe('6');
    expect(wrapper.find('[data-testid="tile-tokens"]').text()).toBe('2,370');
    expect(wrapper.find('[data-testid="tile-estimated"]').text()).toContain('~1,280');
    expect(wrapper.find('[data-testid="tile-cost"]').text()).toBe('~$0.0120');
    expect(wrapper.find('[data-testid="tile-unknown-cost"]').text()).toContain('2 次單價未知');

    // 趨勢圖：Token 模式下實際與預估分開兩組資料
    const last = chartInstances[chartInstances.length - 1];
    expect(last.config.data.labels).toEqual(['2026-11-28', '2026-11-29']);
    expect(last.config.data.datasets.map((d: any) => d.label)).toEqual(['實際 Token', '預估 Token (~)']);
    expect(last.config.data.datasets[1].data).toEqual([1200, 0]);
  });

  it('依金鑰分帳表顯示末 4 碼與已刪除標示，且畫面不含完整金鑰', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(okJson(sampleReport)));
    const wrapper = mount(UsageAnalytics);
    await flushPromises();

    const table = wrapper.find('[data-testid="by-key-table"]');
    expect(table.text()).toContain('實驗室 Claude');
    expect(table.text()).toContain('****9876');
    expect(table.text()).toContain('已刪除');
    expect(table.text()).toContain('（預估 ~1,200）');
    expect(wrapper.html()).not.toContain('encrypted_key');
  });

  it('切換金鑰、模型、狀態與分組時帶入對應查詢參數，匯出連結同步', async () => {
    const fetchMock = vi.fn().mockResolvedValue(okJson(sampleReport));
    vi.stubGlobal('fetch', fetchMock);
    const wrapper = mount(UsageAnalytics);
    await flushPromises();

    await wrapper.find('#usage-key').setValue('3');
    await wrapper.find('#usage-model').setValue('gemini-2.5-flash');
    await wrapper.find('#usage-status').setValue('failed');
    await wrapper.find('#usage-group-by').setValue('week');
    await flushPromises();

    const lastUrl = fetchMock.mock.calls[fetchMock.mock.calls.length - 1][0] as string;
    const params = new URL(lastUrl, 'http://127.0.0.1').searchParams;
    expect(params.get('api_key_id')).toBe('3');
    expect(params.get('model')).toBe('gemini-2.5-flash');
    expect(params.get('status')).toBe('failed');
    expect(params.get('group_by')).toBe('week');

    const href = wrapper.find('a.ua-export').attributes('href')!;
    expect(href.startsWith('/api/dashboard/usage/export?')).toBe(true);
    expect(href).toContain('api_key_id=3');
    expect(href).toContain('group_by=week');
  });

  it('自訂範圍：日期未選齊時不送出、不顯示匯出；選齊後帶 start/end', async () => {
    const fetchMock = vi.fn().mockResolvedValue(okJson(sampleReport));
    vi.stubGlobal('fetch', fetchMock);
    const wrapper = mount(UsageAnalytics);
    await flushPromises();
    const callsBefore = fetchMock.mock.calls.length;

    await wrapper.find('#usage-range').setValue('custom');
    await flushPromises();
    expect(fetchMock.mock.calls.length).toBe(callsBefore);
    expect(wrapper.find('a.ua-export').exists()).toBe(false);

    await wrapper.find('#usage-start').setValue('2026-11-01');
    await wrapper.find('#usage-end').setValue('2026-11-30');
    await wrapper.find('button.ua-btn').trigger('click');
    await flushPromises();

    const lastUrl = fetchMock.mock.calls[fetchMock.mock.calls.length - 1][0] as string;
    expect(lastUrl).toContain('range=custom');
    expect(lastUrl).toContain('start=2026-11-01');
    expect(lastUrl).toContain('end=2026-11-30');
  });

  it('沒有紀錄時顯示空狀態，不畫圖', async () => {
    const empty = { ...sampleReport, totals: bucket(), series: [], by_key: [], by_model: [] };
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(okJson(empty)));
    const wrapper = mount(UsageAnalytics);
    await flushPromises();

    expect(wrapper.find('[data-testid="usage-empty"]').exists()).toBe(true);
    expect(chartInstances.length).toBe(0);
  });

  it('後端回 422 時顯示錯誤訊息（#16 錯誤透明）', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: false,
      status: 422,
      json: async () => ({ detail: { code: 'USAGE_QUERY_INVALID', message: '查詢範圍最多 366 天', param: 'end' } }),
    }));
    const wrapper = mount(UsageAnalytics);
    await flushPromises();
    expect(wrapper.find('.ua-error').text()).toContain('查詢範圍最多 366 天');
  });
});

describe('DashboardView 分頁切換 (P3-07)', () => {
  it('預設顯示限流監控；切到「用量分析」才呼叫用量 API', async () => {
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url.startsWith('/api/dashboard/usage')) return okJson(sampleReport);
      return okJson({ cards: [], reference_meta: { stale: false } });
    });
    vi.stubGlobal('fetch', fetchMock);

    const wrapper = mount(DashboardView);
    await flushPromises();
    expect(wrapper.text()).toContain('限流與用量監控儀表板');
    expect(fetchMock.mock.calls.some(c => String(c[0]).startsWith('/api/dashboard/usage'))).toBe(false);

    await wrapper.find('#dash-tab-usage').trigger('click');
    await flushPromises();
    expect(fetchMock.mock.calls.some(c => String(c[0]).startsWith('/api/dashboard/usage'))).toBe(true);
    expect(wrapper.find('[data-testid="tile-calls"]').text()).toBe('6');
    expect(wrapper.text()).not.toContain('限流與用量監控儀表板');

    wrapper.unmount();
  });
});
