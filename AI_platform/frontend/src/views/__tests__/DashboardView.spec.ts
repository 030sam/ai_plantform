import { describe, it, expect, beforeEach, vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import DashboardView from '../DashboardView.vue';

describe('DashboardView.vue (D-013 / F-12)', () => {
  const mockCards = [
    {
      api_key_id: 1,
      alias: 'Gemini 官方免費金鑰',
      provider: 'gemini',
      model: 'gemini-2.5-flash',
      mode: 'free',
      billing_mode: 'free',
      tier: 'free',
      tier_mismatch_warning: null,
      is_deleted: false,
      is_current_active: true,
      is_recent_used: true,
      doc_url: 'https://ai.google.dev/gemini-api/docs/rate-limits',
      view_limits_url: 'https://aistudio.google.com/rate-limit',
      windows: {
        rpm: { used: 3, limit: 15, remaining: 12, status: 'ok', source: 'user', source_verified_at: null },
        tpm: { used: 12000, limit: 1000000, remaining: 988000, status: 'ok', source: 'reference_verified', source_verified_at: '2026-11-24' },
        rpd: { used: 45, limit: 1500, remaining: 1455, status: 'reference_only', source: 'reference_unverified', source_verified_at: null, resets_at_local: '2026-11-25T16:00:00+08:00' },
      },
      usage: null,
      suspected_exhausted: [],
      recent_errors: [],
    },
    {
      api_key_id: 2,
      alias: 'Anthropic 付費金鑰',
      provider: 'anthropic',
      model: 'claude-3-5-sonnet',
      mode: 'paid',
      billing_mode: 'paid',
      tier: 'tier1',
      tier_mismatch_warning: '配置衝突：金鑰模式為付費 (paid)，但層級仍為 free。',
      is_deleted: false,
      is_current_active: false,
      is_recent_used: false,
      doc_url: null,
      view_limits_url: null,
      windows: {
        rpm: { used: 0, limit: null, remaining: null, status: 'unconfigured', source: 'none' },
        tpm: { used: 0, limit: null, remaining: null, status: 'unconfigured', source: 'none' },
        rpd: { used: 0, limit: null, remaining: null, status: 'unconfigured', source: 'none' },
      },
      usage: {
        tokens: 35000,
        usd: 0.525,
        is_estimated: true,
        spend_10min_usd: 0.12,
        spend_limit_10min_usd: 10,
        soft_limit_usd: 3.0,
        hard_limit_usd: 5.0,
        soft_limit_progress: 0.175,
        hard_limit_progress: 0.105,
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
  });

  it('F-12: 正確渲染來源標籤 (使用者設定、已查證、未驗證、未設定)', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        cards: mockCards,
        reference_meta: { stale: false, stale_days: 0, last_reviewed: '2026-11-24' },
      }),
    }));

    const wrapper = mount(DashboardView);
    await flushPromises();

    // 檢查卡片上的來源標籤
    expect(wrapper.text()).toContain('使用者設定');
    expect(wrapper.text()).toContain('參考值 (已查證 2026-11-24)');
    expect(wrapper.text()).toContain('參考值 (未驗證)');
  });

  it('F-12: 參考檔過期 (stale=true) 時正確渲染頂部警告橫幅與外連連結', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        cards: mockCards,
        reference_meta: { stale: true, stale_days: 42, last_reviewed: '2026-10-13' },
      }),
    }));

    const wrapper = mount(DashboardView);
    await flushPromises();

    const banner = wrapper.find('.stale-banner');
    expect(banner.exists()).toBe(true);
    expect(banner.text()).toContain('已逾 42 天未核對');
  });

  it('F-12: 付費模式 Key 呈現使用量視圖 (Token、USD、10分鐘支出、軟硬上限) 而非三視窗', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        cards: mockCards,
        reference_meta: { stale: false },
      }),
    }));

    const wrapper = mount(DashboardView);
    await flushPromises();

    // 預設只顯示目前 API Key (api_key_id: 1)
    expect(wrapper.findAll('.limit-card')).toHaveLength(1);

    // 透過畫面選項切換顯示全部金鑰
    await wrapper.find('#dashboard-key-select').setValue('all');

    // 檢查付費卡片
    const cards = wrapper.findAll('.limit-card');
    expect(cards).toHaveLength(2);
    const paidCard = cards[1];
    expect(paidCard.text()).toContain('累計使用 Token');
    expect(paidCard.text()).toContain('35,000');
    expect(paidCard.text()).toContain('$0.525');
    expect(paidCard.text()).toContain('每月軟上限 (Soft Limit)');
    expect(paidCard.text()).toContain('每月硬上限 (Hard Limit - 達標即阻擋)');

    // 檢查配置衝突警告
    expect(paidCard.find('.alert-box.mismatch').exists()).toBe(true);
  });

  it('預設僅顯示目前選擇的 API Key，並可透過畫面選單切換其他 API Key', async () => {
    window.localStorage.setItem('ai_platform_selected_key_id', '2');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        cards: mockCards,
        reference_meta: { stale: false },
      }),
    }));

    const wrapper = mount(DashboardView);
    await flushPromises();

    // 目前選中 Key 2，預設畫面只出現 Key 2 的卡片
    const cards = wrapper.findAll('.limit-card');
    expect(cards).toHaveLength(1);
    expect(cards[0].text()).toContain('Anthropic 付費金鑰');

    // 切換選單至 Key 1
    await wrapper.find('#dashboard-key-select').setValue('key:1');
    const switchedCards = wrapper.findAll('.limit-card');
    expect(switchedCards).toHaveLength(1);
    expect(switchedCards[0].text()).toContain('Gemini 官方免費金鑰');
  });

  it('錯誤區塊僅顯示錯誤代號、支援多行錯誤內容且提供單筆刪除與全部清除按鈕', async () => {
    const cardsWithErrors = [
      {
        ...mockCards[0],
        recent_errors: [
          {
            id: 101,
            at: '2026-11-25T03:00:00Z',
            http_status: 429,
            error_code: 'RATE_LIMITED',
            message: 'Line 1: High demand\nLine 2: Retry later',
          },
          {
            id: 102,
            at: '2026-11-25T03:01:00Z',
            http_status: 503,
            error_code: 'NETWORK_ERROR',
            message: 'Upstream temporary unavailable',
          },
        ],
      },
    ];

    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        cards: cardsWithErrors,
        reference_meta: { stale: false },
      }),
    });
    vi.stubGlobal('fetch', fetchMock);

    const wrapper = mount(DashboardView);
    await flushPromises();

    // 錯誤徽章只顯示錯誤代號（不含 http_status 429）
    const badges = wrapper.findAll('.error-badge');
    expect(badges).toHaveLength(2);
    expect(badges[0].text()).toBe('RATE_LIMITED');
    expect(badges[1].text()).toBe('NETWORK_ERROR');

    // 報錯內容存在於多行容器內
    expect(wrapper.find('.errors-scroll-box').exists()).toBe(true);
    expect(wrapper.findAll('.error-msg')[0].text()).toContain('Line 1: High demand');

    // 單筆刪除第一筆錯誤
    await wrapper.findAll('.delete-error-btn')[0].trigger('click');
    await flushPromises();
    expect(fetchMock).toHaveBeenCalledWith('/api/dashboard/errors/101', { method: 'DELETE' });
    expect(wrapper.findAll('.error-item')).toHaveLength(1);

    // 點擊清除錯誤按鈕清空剩餘錯誤
    await wrapper.find('.clear-errors-btn').trigger('click');
    await flushPromises();
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/dashboard/errors?api_key_id=1&model=gemini-2.5-flash',
      { method: 'DELETE' },
    );
    expect(wrapper.find('.recent-errors-section').exists()).toBe(false);
  });

  it('D-075：帶目前金鑰查詢、沒卡片的金鑰也能選、金鑰與模型分兩列、供應商不符時提醒', async () => {
    window.localStorage.setItem('ai_platform_selected_key_id', '1');
    const mismatchCard = {
      ...mockCards[0],
      model: 'claude-sonnet-5-5',
      is_current_active: false,
      is_recent_used: false,
      model_provider_mismatch: true,
    };
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        keys: [
          { api_key_id: 1, alias: 'Gemini 官方免費金鑰', provider: 'gemini', is_deleted: false },
          { api_key_id: 3, alias: 'LM Studio', provider: 'openai', is_deleted: false },
        ],
        cards: [mockCards[0], mismatchCard],
        reference_meta: { stale: false },
      }),
    });
    vi.stubGlobal('fetch', fetchMock);

    const wrapper = mount(DashboardView);
    await flushPromises();

    const url = String(fetchMock.mock.calls[0][0]);
    expect(url).toContain('active_key_id=1');
    expect(url).toContain('active_model=gemini-2.5-flash');

    // 沒有卡片的自架金鑰也在選單
    const keyOptions = wrapper.findAll('#dashboard-key-select option').map(o => o.text());
    expect(keyOptions.some(t => t.includes('LM Studio'))).toBe(true);

    // 每張卡片都有「金鑰」「模型」兩列
    const cards = wrapper.findAll('.limit-card');
    expect(cards).toHaveLength(2);
    expect(cards[0].find('.key-row').text()).toContain('Gemini 官方免費金鑰');
    expect(cards[0].find('.model-row').text()).toContain('gemini-2.5-flash');
    expect(cards[0].find('.provider-mismatch').exists()).toBe(false);
    expect(cards[1].find('.model-row').text()).toContain('claude-sonnet-5-5');
    expect(cards[1].find('.provider-mismatch').text()).toContain('不是 gemini 的模型');

    // 模型下拉選單篩選
    await wrapper.find('#dashboard-model-select').setValue('claude-sonnet-5-5');
    expect(wrapper.findAll('.limit-card')).toHaveLength(1);

    // 切到沒有紀錄的金鑰：顯示提示而不是「尚未配置任何 API Key」
    await wrapper.find('#dashboard-key-select').setValue('key:3');
    expect(wrapper.findAll('.limit-card')).toHaveLength(0);
    expect(wrapper.find('[data-testid="dashboard-no-cards"]').exists()).toBe(true);
  });
});
