import { describe, it, expect } from 'vitest';
import { mount } from '@vue/test-utils';
import ModelSelectorWidget from '../ModelSelectorWidget.vue';

describe('ModelSelectorWidget.vue (自架 API 位置)', () => {
  it('可在「自架 API」分頁輸入自架 API 位置與模型名稱並套用回傳', async () => {
    const wrapper = mount(ModelSelectorWidget, {
      props: {
        modelValue: 'gemini-2.5-flash',
        baseUrl: '',
      },
    });

    // 展開模型選擇面板
    await wrapper.find('.floating-trigger-btn').trigger('click');

    // 切換至「自架 API」分頁
    const customTab = wrapper.find('[data-tab="custom"]');
    expect(customTab.exists()).toBe(true);
    await customTab.trigger('click');

    // 填入自架 API 位置與模型名稱
    await wrapper.find('#custom-api-base-url').setValue('http://127.0.0.1:11434/v1');
    await wrapper.find('#custom-model-id').setValue('qwen2.5:14b');

    await wrapper.find('.apply-custom-btn').trigger('click');

    expect(wrapper.emitted('update:baseUrl')).toEqual([['http://127.0.0.1:11434/v1']]);
    expect(wrapper.emitted('update:modelValue')).toEqual([['qwen2.5:14b']]);
    expect(wrapper.emitted('change')).toEqual([['qwen2.5:14b', 'http://127.0.0.1:11434/v1']]);
  });

  it('未填寫自架 API 位置時顯示錯誤提示', async () => {
    const wrapper = mount(ModelSelectorWidget, {
      props: {
        modelValue: 'gemini-2.5-flash',
        baseUrl: '',
      },
    });

    await wrapper.find('.floating-trigger-btn').trigger('click');
    await wrapper.find('[data-tab="custom"]').trigger('click');
    await wrapper.find('#custom-model-id').setValue('llama3.3');
    await wrapper.find('.apply-custom-btn').trigger('click');

    expect(wrapper.find('.custom-form-error').text()).toContain('請輸入自架 API 位置');
    expect(wrapper.emitted('update:modelValue')).toBeUndefined();
  });
});
