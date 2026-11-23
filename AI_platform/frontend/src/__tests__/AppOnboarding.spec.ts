import { describe, it, expect, beforeEach, vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import App from '../App.vue';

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

describe('App.vue Onboarding Flow', () => {
  const STORAGE_KEY = 'ai_platform_onboarding_completed';
  let store: Record<string, string> = {};

  beforeEach(() => {
    store = {};
    const mockStorage = {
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
    };

    Object.defineProperty(window, 'localStorage', {
      value: mockStorage,
      writable: true,
      configurable: true,
    });

    // Mock fetch for /api/health
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        status: 'ok',
        app: 'ai_platform',
        version: '0.1.0',
        llm_mode: 'mock',
      }),
    }));
  });

  it('初次開啟（localStorage 無紀錄）時，自動開啟新手指引 Modal', async () => {
    const wrapper = mount(App);
    await flushPromises();

    // 應存在 onboarding-overlay
    expect(wrapper.find('.onboarding-overlay').exists()).toBe(true);
    expect(wrapper.find('.step-title').text()).toContain('歡迎使用 AI Platform');
  });

  it('若已完成過指引（localStorage 有紀錄），初次開啟不會自動彈出', async () => {
    store[STORAGE_KEY] = 'true';
    const wrapper = mount(App);
    await flushPromises();

    // 不應彈出 onboarding-overlay
    expect(wrapper.find('.onboarding-overlay').exists()).toBe(false);
  });

  it('使用者可隨時點擊頂部導航列的「💡 新手指引」重新開啟導引', async () => {
    store[STORAGE_KEY] = 'true';
    const wrapper = mount(App);
    await flushPromises();

    expect(wrapper.find('.onboarding-overlay').exists()).toBe(false);

    // 點擊頂部的「指引」按鈕
    const guideBtn = wrapper.find('.guide-btn');
    expect(guideBtn.exists()).toBe(true);
    await guideBtn.trigger('click');

    // 成功手動再次喚起指引
    expect(wrapper.find('.onboarding-overlay').exists()).toBe(true);
  });
});
