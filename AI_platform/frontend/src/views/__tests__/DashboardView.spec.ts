import { describe, it, expect, beforeEach, vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import DashboardView from '../DashboardView.vue';

describe('DashboardView.vue', () => {
  const mockCards = [
    {
      api_key_id: 1,
      alias: 'Gemini 官方免費金鑰',
      provider: 'gemini',
      model: 'gemini-2.5-flash',
      model_display_name: 'Gemini 2.5 Flash',
      billing_mode: 'free',
      is_deleted: false,
      is_current_active: true,
      is_recent_used: true,
      paid_tier_specs: {
        rpm: 1000,
        tpm: 4000000,
        rpd: '無每日上限 (Pay-as-you-go)',
        privacy: '零數據訓練保證 (資料絕不用於模型訓練)',
        pricing: '輸入 $0.075 / 1M，輸出 $0.30 / 1M',
      },
      windows: {
        rpm: { used: 3, limit: 15, remaining: 12, status: 'ok' },
        tpm: { used: 12000, limit: 1000000, remaining: 988000, status: 'ok' },
        rpd: { used: 45, limit: 1500, remaining: 1455, status: 'ok', resets_at_local: '2026-11-24T16:00:00+08:00' },
        is_default_baseline: true,
      },
      suspected_exhausted: [],
      recent_errors: [],
    },
    {
      api_key_id: 1,
      alias: 'Gemini 官方免費金鑰',
      provider: 'gemini',
      model: 'gemini-2.5-pro',
      model_display_name: 'Gemini 2.5 Pro',
      billing_mode: 'free',
      is_deleted: false,
      is_current_active: false,
      is_recent_used: false,
      paid_tier_specs: {
        rpm: 360,
        tpm: 2000000,
        rpd: '無每日上限 (Pay-as-you-go)',
        privacy: '零數據訓練保證 (資料絕不用於模型訓練)',
        pricing: '輸入 $1.25 / 1M，輸出 $5.00 / 1M',
      },
      windows: {
        rpm: { used: 0, limit: 2, remaining: 2, status: 'ok' },
        tpm: { used: 0, limit: 32000, remaining: 32000, status: 'ok' },
        rpd: { used: 0, limit: 50, remaining: 50, status: 'ok' },
      },
      suspected_exhausted: [],
      recent_errors: [],
    },
  ];

  beforeEach(() => {
    const store: Record<string, string> = {
      ai_platform_selected_model: 'gemini-2.5-flash',
    };
    const mockStorage = {
      getItem: vi.fn((key: string) => store[key] ?? null),
      setItem: vi.fn((key: string, value: string) => {
        store[key] = value;
      }),
      removeItem: vi.fn((key: string) => {
        delete store[key];
      }),
      clear: vi.fn(() => {}),
    };
    Object.defineProperty(window, 'localStorage', {
      value: mockStorage,
      writable: true,
      configurable: true,
    });
    vi.restoreAllMocks();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ cards: mockCards }),
    }));
  });

  it('正確渲染當前選擇模型標記與 RPM / TPM / RPD 配額', async () => {
    const wrapper = mount(DashboardView);
    await flushPromises();

    // 應該渲染兩張卡片
    const cards = wrapper.findAll('.limit-card');
    expect(cards.length).toBe(2);

    // 第一張卡片為當前對話模型 (is_current_active)
    const activeBadge = wrapper.find('.active-badge');
    expect(activeBadge.exists()).toBe(true);
    expect(activeBadge.text()).toContain('目前對話模型');

    // 檢查 RPM、TPM、RPD 標記
    expect(wrapper.text()).toContain('每分鐘請求數 (RPM)');
    expect(wrapper.text()).toContain('每分鐘輸入 Token (TPM)');
    expect(wrapper.text()).toContain('每日請求次數 (RPD)');
    expect(wrapper.text()).toContain('3 / 15');
  });

  it('對於具備免費層的 Gemini 模型，顯示新增的「付費方案欄位」對照區塊', async () => {
    const wrapper = mount(DashboardView);
    await flushPromises();

    // 應該存在付費方案規格欄位
    const paidColumn = wrapper.find('.paid-column');
    expect(paidColumn.exists()).toBe(true);
    expect(paidColumn.text()).toContain('付費方案欄位 (Pay-as-you-go)');

    // 檢查付費規格值
    expect(paidColumn.text()).toContain('1,000 RPM');
    expect(paidColumn.text()).toContain('4,000,000 TPM');
    expect(paidColumn.text()).toContain('無每日上限 (Pay-as-you-go)');
    expect(paidColumn.text()).toContain('零數據訓練保證');
  });

  it('支援上方模型切換標籤進行即時篩選', async () => {
    const wrapper = mount(DashboardView);
    await flushPromises();

    const filterBtns = wrapper.findAll('.filter-btn');
    expect(filterBtns.length).toBe(3); // 全部、gemini-2.5-flash、gemini-2.5-pro

    // 點擊篩選 gemini-2.5-pro
    await filterBtns[2].trigger('click');
    const filteredCards = wrapper.findAll('.limit-card');
    expect(filteredCards.length).toBe(1);
    expect(filteredCards[0].text()).toContain('Gemini 2.5 Pro');
  });
});
