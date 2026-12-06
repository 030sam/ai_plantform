import { describe, it, expect, beforeEach, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import ConversationSidebar, { SidebarConversationItem } from '../ConversationSidebar.vue';

const sampleConversations: SidebarConversationItem[] = [
  { id: 1, title: '置頂系統設計', is_pinned: true, updated_at: new Date().toISOString() },
  { id: 2, title: '一般技術問答', is_pinned: false, updated_at: new Date().toISOString() },
  { id: 3, title: '除錯紀錄討論', is_pinned: false, updated_at: new Date().toISOString() },
];

describe('ConversationSidebar.vue', () => {
  beforeEach(() => {
    // 用記憶體版的 localStorage（和其他 spec 相同做法）：較新的 Node 內建的 localStorage
    // 會蓋過 jsdom 的版本，沒有 clear() 等方法（PO 2026-12-06 跑測試時遇到）
    let store: Record<string, string> = {};
    Object.defineProperty(window, 'localStorage', {
      value: {
        getItem: vi.fn((key: string) => (key in store ? store[key] : null)),
        setItem: vi.fn((key: string, val: string) => {
          store[key] = String(val);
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
  });

  it('顯示對話清單並在每列提供漢堡圖示欄位，點擊後開啟包含置頂、修改標籤、刪除的方框選單', async () => {
    const wrapper = mount(ConversationSidebar, {
      props: {
        conversations: sampleConversations,
        activeConvId: 2,
      },
    });

    // 確認「已置頂」與「近期對話」區段皆正確渲染
    expect(wrapper.text()).toContain('已置頂');
    expect(wrapper.text()).toContain('近期對話');

    // 每筆對話都有漢堡按鈕欄位
    const menuBtns = wrapper.findAll('.conv-menu-btn');
    expect(menuBtns).toHaveLength(3);

    // 預設選單方框未展開
    expect(wrapper.find('.conv-action-popover').exists()).toBe(false);

    // 點擊第二筆（未置頂）的漢堡按鈕
    await menuBtns[1].trigger('click');

    const popover = wrapper.find('.conv-action-popover');
    expect(popover.exists()).toBe(true);
    expect(popover.text()).toContain('置頂');
    expect(popover.text()).toContain('修改標籤');
    expect(popover.text()).toContain('刪除');
  });

  it('點擊置頂／取消置頂按鈕會觸發 toggle-pin 事件並關閉選單', async () => {
    const wrapper = mount(ConversationSidebar, {
      props: {
        conversations: sampleConversations,
        activeConvId: 2,
      },
    });

    const menuBtns = wrapper.findAll('.conv-menu-btn');
    // 第一筆為已置頂，應顯示「取消置頂」
    await menuBtns[0].trigger('click');
    const pinBtn = wrapper.find('[data-action="pin"]');
    expect(pinBtn.text()).toContain('取消置頂');
    await pinBtn.trigger('click');

    expect(wrapper.emitted('toggle-pin')).toEqual([[1, false]]);
    expect(wrapper.find('.conv-action-popover').exists()).toBe(false);

    // 第二筆未置頂，點擊後應觸發置頂 true
    await menuBtns[1].trigger('click');
    await wrapper.find('[data-action="pin"]').trigger('click');
    expect(wrapper.emitted('toggle-pin')?.[1]).toEqual([2, true]);
  });

  it('點擊「修改標籤」進入行內編輯並於送出時觸發 rename 事件', async () => {
    const wrapper = mount(ConversationSidebar, {
      props: {
        conversations: sampleConversations,
        activeConvId: 2,
      },
    });

    const menuBtns = wrapper.findAll('.conv-menu-btn');
    await menuBtns[1].trigger('click');
    await wrapper.find('[data-action="rename"]').trigger('click');

    const input = wrapper.find('[data-rename-input="2"]');
    expect(input.exists()).toBe(true);
    await input.setValue('重新命名後的新標籤');
    await input.trigger('keydown.enter');

    expect(wrapper.emitted('rename')).toEqual([[2, '重新命名後的新標籤']]);
  });

  it('點擊「刪除」顯示確認框並於確認後觸發 delete 事件', async () => {
    const wrapper = mount(ConversationSidebar, {
      props: {
        conversations: sampleConversations,
        activeConvId: 2,
      },
    });

    const menuBtns = wrapper.findAll('.conv-menu-btn');
    await menuBtns[2].trigger('click');
    await wrapper.find('[data-action="delete"]').trigger('click');

    // 出現確認方框，尚未發出 delete
    expect(wrapper.find('.delete-confirm-box').exists()).toBe(true);
    expect(wrapper.emitted('delete')).toBeUndefined();

    await wrapper.find('.confirm-delete-btn').trigger('click');
    expect(wrapper.emitted('delete')).toEqual([[3]]);
    expect(wrapper.find('.conv-action-popover').exists()).toBe(false);
  });

  it('支援依對話標籤搜尋過濾', async () => {
    const wrapper = mount(ConversationSidebar, {
      props: {
        conversations: sampleConversations,
        activeConvId: 1,
      },
    });

    const searchInput = wrapper.find('.search-input');
    await searchInput.setValue('除錯');

    const items = wrapper.findAll('.conv-item');
    expect(items).toHaveLength(1);
    expect(items[0].text()).toContain('除錯紀錄討論');
  });

  it('收合按鈕：收成窄條、記到 localStorage、回報父層；再按一次展開', async () => {
    const wrapper = mount(ConversationSidebar, {
      props: { conversations: sampleConversations, activeConvId: 2 },
    });

    // 載入時回報目前狀態（預設展開）
    expect(wrapper.emitted('collapse-change')).toEqual([[false]]);
    expect(wrapper.find('aside').classes()).not.toContain('collapsed');

    await wrapper.find('[data-testid="sidebar-toggle"]').trigger('click');

    expect(wrapper.find('aside').classes()).toContain('collapsed');
    expect(wrapper.find('[data-testid="sidebar-rail"]').exists()).toBe(true);
    expect(wrapper.find('.search-input').exists()).toBe(false);
    expect(wrapper.findAll('.conv-item')).toHaveLength(0);
    expect(localStorage.getItem('ai_platform_sidebar_collapsed')).toBe('1');
    expect(wrapper.emitted('collapse-change')?.slice(-1)[0]).toEqual([true]);

    // 窄條上的展開按鈕
    await wrapper.find('[data-testid="sidebar-toggle"]').trigger('click');
    expect(wrapper.find('aside').classes()).not.toContain('collapsed');
    expect(wrapper.findAll('.conv-item')).toHaveLength(3);
    expect(localStorage.getItem('ai_platform_sidebar_collapsed')).toBe('0');
    expect(wrapper.emitted('collapse-change')?.slice(-1)[0]).toEqual([false]);
  });

  it('記住的收合狀態：重新載入時直接以窄條顯示，窄條上仍可新增與切換對話', async () => {
    localStorage.setItem('ai_platform_sidebar_collapsed', '1');
    const wrapper = mount(ConversationSidebar, {
      props: { conversations: sampleConversations, activeConvId: 2, streamingConvIds: [3] },
    });

    expect(wrapper.emitted('collapse-change')).toEqual([[true]]);
    expect(wrapper.find('aside').classes()).toContain('collapsed');

    // 置頂在前；目前對話標示 active；背景生成中有小點
    const railItems = wrapper.findAll('[data-testid="rail-conv"]');
    expect(railItems).toHaveLength(3);
    expect(railItems[0].attributes('title')).toBe('置頂系統設計');
    expect(railItems[1].classes()).toContain('active');
    expect(railItems[2].find('.rail-streaming-dot').exists()).toBe(true);

    await railItems[2].trigger('click');
    expect(wrapper.emitted('select')).toEqual([[3]]);

    await wrapper.find('[data-testid="rail-new-chat"]').trigger('click');
    expect(wrapper.emitted('create')).toHaveLength(1);

    // 點搜尋會展開側欄
    await wrapper.find('[data-testid="rail-search"]').trigger('click');
    expect(wrapper.find('aside').classes()).not.toContain('collapsed');
    expect(wrapper.find('.search-input').exists()).toBe(true);
  });
});
