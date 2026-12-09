import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { mount, type VueWrapper } from '@vue/test-utils';
import GuidedTour from '../tour/GuidedTour.vue';
import { TOUR_STEPS, TOUR_STORAGE_KEY, TOUR_VERSION, type TourStep } from '../tour/tourSteps';

// D-060：畫面聚焦式新手導覽

const TEST_STEPS: TourStep[] = [
  { id: 'a', tab: 'chat', targets: ['.fake-target'], icon: 'A', title: '聚焦步驟', body: '說明 A' },
  { id: 'b', tab: 'chat', targets: ['.not-exist'], icon: 'B', title: '找不到元件', body: '說明 B', missingHint: '目前畫面沒有這個按鈕' },
  { id: 'c', tab: 'keys', targets: ['.keys-target'], icon: 'C', title: '換分頁', body: '說明 C' },
  { id: 'd', tab: 'keys', targets: [], icon: 'D', title: '最後一步', body: '說明 D' },
];

function rect(top: number, left: number, width: number, height: number): DOMRect {
  return { top, left, width, height, bottom: top + height, right: left + width, x: left, y: top, toJSON: () => ({}) } as DOMRect;
}

function addTarget(cls: string, box: DOMRect): HTMLElement {
  const el = document.createElement('div');
  el.className = cls;
  el.getBoundingClientRect = () => box;
  document.body.appendChild(el);
  return el;
}

describe('GuidedTour.vue', () => {
  let store: Record<string, string> = {};
  let wrapper: VueWrapper | null = null;
  const extraEls: HTMLElement[] = [];

  beforeEach(() => {
    vi.useFakeTimers();
    store = {};
    Object.defineProperty(window, 'localStorage', {
      value: {
        getItem: vi.fn((k: string) => store[k] ?? null),
        setItem: vi.fn((k: string, v: string) => {
          store[k] = v;
        }),
        removeItem: vi.fn((k: string) => {
          delete store[k];
        }),
        clear: vi.fn(() => {
          store = {};
        }),
      },
      writable: true,
      configurable: true,
    });
  });

  afterEach(() => {
    wrapper?.unmount();
    wrapper = null;
    extraEls.splice(0).forEach((el) => el.remove());
    vi.useRealTimers();
  });

  it('isOpen 為 false 時不渲染', () => {
    wrapper = mount(GuidedTour, { props: { isOpen: false, currentTab: 'chat' } });
    expect(wrapper.find('[data-testid="guided-tour"]').exists()).toBe(false);
  });

  it('預設步驟：第一步是歡迎，卡片置中、沒有聚焦框、上一步停用', async () => {
    wrapper = mount(GuidedTour, { props: { isOpen: true, currentTab: 'chat' }, attachTo: document.body });
    await vi.advanceTimersByTimeAsync(0);
    expect(wrapper.find('[data-testid="tour-title"]').text()).toContain('歡迎使用');
    expect(wrapper.find('[data-testid="tour-count"]').text()).toBe(`1 / ${TOUR_STEPS.length}`);
    expect(wrapper.find('[data-testid="tour-spot"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="tour-card"]').classes()).toContain('is-centered');
    expect((wrapper.find('[data-testid="tour-prev"]').element as HTMLButtonElement).disabled).toBe(true);
  });

  it('預設步驟涵蓋主要功能，且每一步都有標題與說明', () => {
    const ids = TOUR_STEPS.map((s) => s.id);
    for (const id of ['keys', 'sidebar', 'model', 'composer', 'pdf', 'image', 'image-gen', 'web-search', 'thinking', 'quick-actions', 'dashboard', 'gallery', 'modes']) {
      expect(ids).toContain(id);
    }
    for (const s of TOUR_STEPS) {
      expect(s.title.length).toBeGreaterThan(0);
      expect(s.body.length).toBeGreaterThan(0);
    }
  });

  it('找到元件時顯示聚焦框，位置是元件外擴 6px，卡片放在旁邊', async () => {
    extraEls.push(addTarget('fake-target', rect(100, 120, 80, 30)));
    wrapper = mount(GuidedTour, { props: { isOpen: true, currentTab: 'chat', steps: TEST_STEPS }, attachTo: document.body });
    await vi.advanceTimersByTimeAsync(0);

    const spot = wrapper.find('[data-testid="tour-spot"]');
    expect(spot.exists()).toBe(true);
    const style = (spot.element as HTMLElement).style;
    expect(style.top).toBe('94px');
    expect(style.left).toBe('114px');
    expect(style.width).toBe('92px');
    expect(style.height).toBe('42px');
    const card = wrapper.find('[data-testid="tour-card"]');
    expect(card.classes()).not.toContain('is-centered');
    expect(card.classes()).toContain('place-bottom');
  });

  it('找不到元件時卡片置中並顯示 missingHint，導覽不會卡住', async () => {
    extraEls.push(addTarget('fake-target', rect(100, 120, 80, 30)));
    wrapper = mount(GuidedTour, { props: { isOpen: true, currentTab: 'chat', steps: TEST_STEPS }, attachTo: document.body });
    await vi.advanceTimersByTimeAsync(0);

    await wrapper.find('[data-testid="tour-next"]').trigger('click');
    await vi.advanceTimersByTimeAsync(500);

    expect(wrapper.find('[data-testid="tour-title"]').text()).toBe('找不到元件');
    expect(wrapper.find('[data-testid="tour-spot"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="tour-missing"]').text()).toContain('目前畫面沒有這個按鈕');
    expect(wrapper.find('[data-testid="tour-card"]').classes()).toContain('is-centered');
  });

  it('步驟在別的分頁時會 emit navigateTab，元件出現後再聚焦', async () => {
    wrapper = mount(GuidedTour, { props: { isOpen: true, currentTab: 'chat', steps: TEST_STEPS }, attachTo: document.body });
    await vi.advanceTimersByTimeAsync(0);
    (wrapper.vm as unknown as { index: number }).index = 2;
    await vi.advanceTimersByTimeAsync(0);

    expect(wrapper.emitted('navigateTab')).toEqual([['keys']]);
    expect(wrapper.find('.tour-loading').exists()).toBe(true);

    // 模擬分頁切換後元件才渲染出來
    await wrapper.setProps({ currentTab: 'keys' });
    extraEls.push(addTarget('keys-target', rect(300, 300, 100, 40)));
    await vi.advanceTimersByTimeAsync(200);

    expect(wrapper.find('[data-testid="tour-spot"]').exists()).toBe(true);
    expect(wrapper.find('.tour-loading').exists()).toBe(false);
  });

  it('鍵盤：Enter／→ 下一步、← 上一步，且攔下按鍵避免送出輸入框', async () => {
    wrapper = mount(GuidedTour, { props: { isOpen: true, currentTab: 'chat', steps: TEST_STEPS }, attachTo: document.body });
    await vi.advanceTimersByTimeAsync(0);

    const enter = new KeyboardEvent('keydown', { key: 'Enter', cancelable: true, bubbles: true });
    window.dispatchEvent(enter);
    await vi.advanceTimersByTimeAsync(500);
    expect(enter.defaultPrevented).toBe(true);
    expect(wrapper.find('[data-testid="tour-count"]').text()).toBe('2 / 4');

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }));
    await vi.advanceTimersByTimeAsync(0);
    expect(wrapper.find('[data-testid="tour-count"]').text()).toBe('3 / 4');

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft' }));
    await vi.advanceTimersByTimeAsync(0);
    expect(wrapper.find('[data-testid="tour-count"]').text()).toBe('2 / 4');
  });

  it('按「跳過」先詢問，按「確定跳過」才寫入導覽版本並 emit close(skip)', async () => {
    wrapper = mount(GuidedTour, { props: { isOpen: true, currentTab: 'chat', steps: TEST_STEPS }, attachTo: document.body });
    await vi.advanceTimersByTimeAsync(0);

    await wrapper.find('[data-testid="tour-skip"]').trigger('click');
    expect(wrapper.find('[data-testid="tour-skip-confirm"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="tour-next"]').exists()).toBe(false);
    expect(wrapper.emitted('close')).toBeFalsy();
    expect(store[TOUR_STORAGE_KEY]).toBeUndefined();

    // 「繼續導覽」回到原本步驟
    await wrapper.find('[data-testid="tour-skip-cancel"]').trigger('click');
    expect(wrapper.find('[data-testid="tour-skip-confirm"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="tour-count"]').text()).toBe('1 / 4');

    await wrapper.find('[data-testid="tour-skip"]').trigger('click');
    await wrapper.find('[data-testid="tour-skip-confirm-btn"]').trigger('click');
    expect(wrapper.emitted('close')).toEqual([['skip']]);
    expect(store[TOUR_STORAGE_KEY]).toBe(TOUR_VERSION);
  });

  it('Esc 也是先詢問：再按 Esc 繼續導覽，按 Enter 確定跳過', async () => {
    wrapper = mount(GuidedTour, { props: { isOpen: true, currentTab: 'chat', steps: TEST_STEPS }, attachTo: document.body });
    await vi.advanceTimersByTimeAsync(0);

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    await vi.advanceTimersByTimeAsync(0);
    expect(wrapper.find('[data-testid="tour-skip-confirm"]').exists()).toBe(true);
    expect(wrapper.emitted('close')).toBeFalsy();

    // 詢問中方向鍵不換步驟
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }));
    await vi.advanceTimersByTimeAsync(0);
    expect(wrapper.find('[data-testid="tour-count"]').text()).toBe('1 / 4');

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    await vi.advanceTimersByTimeAsync(0);
    expect(wrapper.find('[data-testid="tour-skip-confirm"]').exists()).toBe(false);
    expect(wrapper.emitted('close')).toBeFalsy();

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    await vi.advanceTimersByTimeAsync(0);
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }));
    await vi.advanceTimersByTimeAsync(0);
    expect(wrapper.emitted('close')).toEqual([['skip']]);
    expect(store[TOUR_STORAGE_KEY]).toBe(TOUR_VERSION);
  });

  it('點導覽以外的地方不會關閉導覽', async () => {
    wrapper = mount(GuidedTour, { props: { isOpen: true, currentTab: 'chat', steps: TEST_STEPS }, attachTo: document.body });
    await vi.advanceTimersByTimeAsync(0);
    await wrapper.find('[data-testid="tour-blocker"]').trigger('click');
    expect(wrapper.emitted('close')).toBeFalsy();
    expect(wrapper.find('[data-testid="guided-tour"]').exists()).toBe(true);
  });

  it('最後一步按「開始使用」：寫入導覽版本並 emit close(finish)', async () => {
    wrapper = mount(GuidedTour, { props: { isOpen: true, currentTab: 'keys', steps: TEST_STEPS }, attachTo: document.body });
    await vi.advanceTimersByTimeAsync(0);
    (wrapper.vm as unknown as { index: number }).index = 3;
    await vi.advanceTimersByTimeAsync(0);

    const nextBtn = wrapper.find('[data-testid="tour-next"]');
    expect(nextBtn.text()).toContain('開始使用');
    await nextBtn.trigger('click');
    expect(wrapper.emitted('close')).toEqual([['finish']]);
    expect(store[TOUR_STORAGE_KEY]).toBe(TOUR_VERSION);
  });

  it('關閉後不再攔截鍵盤', async () => {
    wrapper = mount(GuidedTour, { props: { isOpen: true, currentTab: 'chat', steps: TEST_STEPS }, attachTo: document.body });
    await vi.advanceTimersByTimeAsync(0);
    await wrapper.setProps({ isOpen: false });

    const enter = new KeyboardEvent('keydown', { key: 'Enter', cancelable: true });
    window.dispatchEvent(enter);
    expect(enter.defaultPrevented).toBe(false);
    expect(wrapper.find('[data-testid="guided-tour"]').exists()).toBe(false);
  });
});
