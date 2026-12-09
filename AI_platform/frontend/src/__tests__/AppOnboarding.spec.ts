import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { mount, type VueWrapper } from '@vue/test-utils';
import App from '../App.vue';
import { TOUR_STORAGE_KEY, TOUR_VERSION } from '../components/tour/tourSteps';

// D-060：新手指引改成畫面聚焦式導覽（GuidedTour）

// Mock child components that might make fetch calls
vi.mock('../views/ChatView.vue', () => ({
  default: { template: '<div class="mock-chat-view"></div>' },
}));
vi.mock('../views/DashboardView.vue', () => ({
  default: { template: '<div class="mock-dashboard-view"></div>' },
}));
vi.mock('../views/KeysView.vue', () => ({
  default: { template: '<div class="mock-keys-view"></div>' },
}));
vi.mock('../views/ModesView.vue', () => ({
  default: { template: '<div class="mock-modes-view"></div>' },
}));
vi.mock('../views/GalleryView.vue', () => ({
  default: { template: '<div class="mock-gallery-view"></div>' },
}));

describe('App.vue 新手導覽', () => {
  let store: Record<string, string> = {};
  let wrapper: VueWrapper | null = null;

  beforeEach(() => {
    vi.useFakeTimers();
    store = {};
    Object.defineProperty(window, 'localStorage', {
      value: {
        getItem: vi.fn((key: string) => store[key] ?? null),
        setItem: vi.fn((key: string, value: string) => {
          store[key] = value;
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

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({ status: 'ok', app: 'ai_platform', version: '0.1.0', llm_mode: 'mock' }),
      }),
    );
  });

  afterEach(() => {
    wrapper?.unmount();
    wrapper = null;
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  async function mountApp() {
    wrapper = mount(App, { attachTo: document.body });
    await vi.advanceTimersByTimeAsync(0);
    return wrapper;
  }

  it('初次開啟（沒有紀錄）時自動開啟導覽，第一步是歡迎', async () => {
    const w = await mountApp();
    expect(w.find('[data-testid="guided-tour"]').exists()).toBe(true);
    expect(w.find('[data-testid="tour-title"]').text()).toContain('歡迎使用');
  });

  it('只看過舊版新手指引（紀錄為 true）時，也會自動開一次新導覽', async () => {
    store[TOUR_STORAGE_KEY] = 'true';
    const w = await mountApp();
    expect(w.find('[data-testid="guided-tour"]').exists()).toBe(true);
  });

  it('讀不到瀏覽器儲存空間時，當作第一次使用，一樣自動開啟導覽', async () => {
    (window.localStorage.getItem as ReturnType<typeof vi.fn>).mockImplementation(() => {
      throw new Error('SecurityError');
    });
    const w = await mountApp();
    expect(w.find('[data-testid="guided-tour"]').exists()).toBe(true);
  });

  it('第一次開啟時導覽沒走完也沒按跳過就離開（重新整理），下次開啟仍會自動出現', async () => {
    const first = await mountApp();
    await first.find('[data-testid="tour-next"]').trigger('click');
    await vi.advanceTimersByTimeAsync(500);
    first.unmount();
    wrapper = null;
    expect(store[TOUR_STORAGE_KEY]).toBeUndefined();

    const second = await mountApp();
    expect(second.find('[data-testid="guided-tour"]').exists()).toBe(true);
  });

  it('看過目前版本的導覽，不會自動彈出', async () => {
    store[TOUR_STORAGE_KEY] = TOUR_VERSION;
    const w = await mountApp();
    expect(w.find('[data-testid="guided-tour"]').exists()).toBe(false);
  });

  it('可隨時點右上角「新手指引」重新開啟導覽', async () => {
    store[TOUR_STORAGE_KEY] = TOUR_VERSION;
    const w = await mountApp();
    await w.find('.guide-btn').trigger('click');
    await vi.advanceTimersByTimeAsync(0);
    expect(w.find('[data-testid="guided-tour"]').exists()).toBe(true);
  });

  it('導覽會切到步驟所在的分頁；按「跳過」回到開始導覽前的分頁', async () => {
    store[TOUR_STORAGE_KEY] = TOUR_VERSION;
    const w = await mountApp();

    // 先切到限流儀表板，再開導覽
    const dashBtn = w.findAll('.nav-btn').find((b) => b.text().includes('限流儀表板'))!;
    await dashBtn.trigger('click');
    expect(w.find('.mock-dashboard-view').exists()).toBe(true);

    await w.find('.guide-btn').trigger('click');
    await vi.advanceTimersByTimeAsync(0);
    // 第一步在對話室
    expect(w.find('.mock-chat-view').exists()).toBe(true);

    // 第三步是金鑰管理
    await w.find('[data-testid="tour-next"]').trigger('click');
    await vi.advanceTimersByTimeAsync(500);
    await w.find('[data-testid="tour-next"]').trigger('click');
    await vi.advanceTimersByTimeAsync(0);
    expect(w.find('[data-testid="tour-title"]').text()).toContain('金鑰');
    expect(w.find('.mock-keys-view').exists()).toBe(true);

    await w.find('[data-testid="tour-skip"]').trigger('click');
    // 跳過要使用者再按一次確認
    expect(w.find('[data-testid="guided-tour"]').exists()).toBe(true);
    await w.find('[data-testid="tour-skip-confirm-btn"]').trigger('click');
    await vi.advanceTimersByTimeAsync(0);
    expect(w.find('[data-testid="guided-tour"]').exists()).toBe(false);
    expect(w.find('.mock-dashboard-view').exists()).toBe(true);
    expect(store[TOUR_STORAGE_KEY]).toBe(TOUR_VERSION);
  });

  it('走完導覽按「開始使用」會關閉並留在對話室', async () => {
    store[TOUR_STORAGE_KEY] = TOUR_VERSION;
    const w = await mountApp();
    await w.find('.guide-btn').trigger('click');
    await vi.advanceTimersByTimeAsync(0);

    // 一路按下一步到最後（每步最多等 2 秒找元件）
    for (let i = 0; i < 40; i++) {
      const btn = w.find('[data-testid="tour-next"]');
      if (!btn.exists()) break;
      const isFinish = btn.text().includes('開始使用');
      await btn.trigger('click');
      await vi.advanceTimersByTimeAsync(2100);
      if (isFinish) break;
    }
    expect(w.find('[data-testid="guided-tour"]').exists()).toBe(false);
    expect(w.find('.mock-chat-view').exists()).toBe(true);
    expect(store[TOUR_STORAGE_KEY]).toBe(TOUR_VERSION);
  });
});
