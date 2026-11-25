import { describe, it, expect } from 'vitest';
import { mount } from '@vue/test-utils';
import ConversationSidebar, { SidebarConversationItem } from '../ConversationSidebar.vue';

const sampleConversations: SidebarConversationItem[] = [
  { id: 1, title: '置頂系統設計', is_pinned: true, updated_at: new Date().toISOString() },
  { id: 2, title: '一般技術問答', is_pinned: false, updated_at: new Date().toISOString() },
  { id: 3, title: '除錯紀錄討論', is_pinned: false, updated_at: new Date().toISOString() },
];

describe('ConversationSidebar.vue', () => {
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
});
