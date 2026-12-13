import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { mount, type VueWrapper } from '@vue/test-utils';
import App from '../App.vue';
import { TOUR_STORAGE_KEY, TOUR_VERSION } from '../components/tour/tourSteps';
import { useTheme } from '../composables/useTheme';

// D-076：淺色／深色主題套用到所有分頁（原本只有對話室，其他分頁固定深色）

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

const TAB_LABELS = ['對話室', '限流儀表板', '圖片庫', '金鑰管理', '模式設定'];

describe('D-076 全站主題', () => {
  let store: Record<string, string> = {};
  let wrapper: VueWrapper | null = null;

  beforeEach(() => {
    vi.useFakeTimers();
    // 導覽已看過，不自動開啟
    store = { [TOUR_STORAGE_KEY]: TOUR_VERSION };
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
        json: async () => ({ status: 'ok' }),
      }),
    );
    useTheme().setTheme('light');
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

  async function gotoTab(w: VueWrapper, label: string) {
    const btn = w.findAll('.nav-btn').find((b) => b.text().includes(label));
    expect(btn, `找不到分頁 ${label}`).toBeTruthy();
    await btn!.trigger('click');
  }

  it('T-76-F01 淺色時每個分頁都是淺色（以前除了對話室都固定深色）', async () => {
    const w = await mountApp();
    for (const label of TAB_LABELS) {
      await gotoTab(w, label);
      expect(w.find('.layout').attributes('data-theme')).toBe('light');
      expect(document.documentElement.getAttribute('data-theme')).toBe('light');
    }
  });

  it('T-76-F02 導覽列的切換鈕在任何分頁都能用，並記住選擇', async () => {
    const w = await mountApp();
    await gotoTab(w, '金鑰管理');
    expect(w.find('[data-testid="theme-switch"]').exists()).toBe(true);

    await w.find('[data-testid="theme-dark"]').trigger('click');
    expect(w.find('.layout').attributes('data-theme')).toBe('dark');
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark');
    expect(store.ai_platform_theme).toBe('dark');
    expect(w.find('[data-testid="theme-dark"]').attributes('aria-pressed')).toBe('true');

    for (const label of TAB_LABELS) {
      await gotoTab(w, label);
      expect(w.find('.layout').attributes('data-theme')).toBe('dark');
    }

    await w.find('[data-testid="theme-light"]').trigger('click');
    expect(w.find('.layout').attributes('data-theme')).toBe('light');
    expect(document.documentElement.getAttribute('data-theme')).toBe('light');
    expect(store.ai_platform_theme).toBe('light');
  });
});
