import { describe, it, expect, beforeEach, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import OnboardingModal from '../OnboardingModal.vue';

describe('OnboardingModal.vue', () => {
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
    vi.restoreAllMocks();
  });

  it('當 isOpen 為 false 時不渲染任何內容', () => {
    const wrapper = mount(OnboardingModal, {
      props: { isOpen: false },
    });
    expect(wrapper.find('.onboarding-overlay').exists()).toBe(false);
  });

  it('當 isOpen 為 true 時渲染第一步內容與正確指示器', () => {
    const wrapper = mount(OnboardingModal, {
      props: { isOpen: true },
    });
    expect(wrapper.find('.onboarding-overlay').exists()).toBe(true);
    expect(wrapper.find('.step-title').text()).toContain('歡迎使用 AI Platform');
    expect(wrapper.find('.step-badge').text()).toContain('步驟 1 / 5');
    // 第一步時「上一步」按鈕應為 disabled
    const prevBtn = wrapper.find('.prev-btn');
    expect((prevBtn.element as HTMLButtonElement).disabled).toBe(true);
  });

  it('點擊「下一步」依序推進步驟，且「上一步」按鈕解除禁用', async () => {
    const wrapper = mount(OnboardingModal, {
      props: { isOpen: true },
    });

    const nextBtn = wrapper.find('.next-btn');
    await nextBtn.trigger('click');

    // 推進到第 2 步：金鑰管理
    expect(wrapper.find('.step-title').text()).toContain('金鑰管理');
    expect(wrapper.find('.step-badge').text()).toContain('步驟 2 / 5');
    const prevBtn = wrapper.find('.prev-btn');
    expect((prevBtn.element as HTMLButtonElement).disabled).toBe(false);

    // 點擊「上一步」能退回第 1 步
    await prevBtn.trigger('click');
    expect(wrapper.find('.step-title').text()).toContain('歡迎使用 AI Platform');
    expect(wrapper.find('.step-badge').text()).toContain('步驟 1 / 5');
  });

  it('點擊圓點指示器可直接跳轉到指定步驟', async () => {
    const wrapper = mount(OnboardingModal, {
      props: { isOpen: true },
    });

    const dotButtons = wrapper.findAll('.dot-btn');
    expect(dotButtons.length).toBe(5);

    // 點擊第 3 個圓點 (索引 2，即步驟 3：右下角模型選擇器)
    await dotButtons[2].trigger('click');
    expect(wrapper.find('.step-title').text()).toContain('首頁右下角快速模型選擇器');
    expect(wrapper.find('.step-badge').text()).toContain('步驟 3 / 5');
  });

  it('點擊跳轉動作按鈕時會觸發 navigateTab 事件', async () => {
    const wrapper = mount(OnboardingModal, {
      props: { isOpen: true },
    });

    // 跳轉到第 2 步 (金鑰管理)
    const dotButtons = wrapper.findAll('.dot-btn');
    await dotButtons[1].trigger('click');

    const actionBtn = wrapper.find('.step-action-btn');
    expect(actionBtn.exists()).toBe(true);
    expect(actionBtn.text()).toContain('前往配置金鑰');

    await actionBtn.trigger('click');
    expect(wrapper.emitted('navigateTab')).toBeTruthy();
    expect(wrapper.emitted('navigateTab')![0]).toEqual(['keys']);
  });

  it('點擊「跳過指引」會將完成狀態寫入 localStorage 並 emit close', async () => {
    const wrapper = mount(OnboardingModal, {
      props: { isOpen: true },
    });

    expect(window.localStorage.getItem(STORAGE_KEY)).toBeNull();

    const skipBtn = wrapper.find('.skip-btn');
    await skipBtn.trigger('click');

    expect(wrapper.emitted('close')).toBeTruthy();
    expect(window.localStorage.getItem(STORAGE_KEY)).toBe('true');
  });

  it('在最後一步點擊「開始使用」會寫入 localStorage 並 emit close', async () => {
    const wrapper = mount(OnboardingModal, {
      props: { isOpen: true },
    });

    // 直接點擊最後一個圓點 (步驟 5)
    const dotButtons = wrapper.findAll('.dot-btn');
    await dotButtons[4].trigger('click');

    expect(wrapper.find('.step-title').text()).toContain('開始您的第一次極速對話');
    expect(wrapper.find('.next-btn').exists()).toBe(false);

    const finishBtn = wrapper.find('.finish-btn');
    expect(finishBtn.exists()).toBe(true);
    expect(finishBtn.text()).toContain('開始使用 🚀');

    await finishBtn.trigger('click');
    expect(wrapper.emitted('close')).toBeTruthy();
    expect(window.localStorage.getItem(STORAGE_KEY)).toBe('true');
  });

  it('支援鍵盤導航：ArrowRight 下一步、ArrowLeft 上一步、Escape 跳過', async () => {
    const wrapper = mount(OnboardingModal, {
      props: { isOpen: true },
      attachTo: document.body,
    });

    // 模擬鍵盤 ArrowRight
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }));
    await wrapper.vm.$nextTick();
    expect(wrapper.find('.step-badge').text()).toContain('步驟 2 / 5');

    // 模擬鍵盤 ArrowLeft
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft' }));
    await wrapper.vm.$nextTick();
    expect(wrapper.find('.step-badge').text()).toContain('步驟 1 / 5');

    // 模擬鍵盤 Escape
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    await wrapper.vm.$nextTick();
    expect(wrapper.emitted('close')).toBeTruthy();
    expect(window.localStorage.getItem(STORAGE_KEY)).toBe('true');

    wrapper.unmount();
  });
});
