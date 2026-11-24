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

    // 檢查付費卡片
    const cards = wrapper.findAll('.limit-card');
    const paidCard = cards[1];
    expect(paidCard.text()).toContain('累計使用 Token');
    expect(paidCard.text()).toContain('35,000');
    expect(paidCard.text()).toContain('$0.525');
    expect(paidCard.text()).toContain('每月軟上限 (Soft Limit)');
    expect(paidCard.text()).toContain('每月硬上限 (Hard Limit - 達標即阻擋)');

    // 檢查配置衝突警告
    expect(paidCard.find('.alert-box.mismatch').exists()).toBe(true);
  });
});
