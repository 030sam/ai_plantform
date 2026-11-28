import { describe, it, expect, vi, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ModelSelectorWidget from '../ModelSelectorWidget.vue';

afterEach(() => {
  vi.restoreAllMocks();
});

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

  it('可透過搜尋按鈕取得自架來源模型清單並點擊選填', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true,
      json: async () => ({
        base_url: 'http://localhost:1235/v1',
        models: [
          { id: 'google/gemma-4-e2b', status: 'running', model_type: 'llm' },
          { id: 'google/gemma-4-12b-qat', status: 'available', model_type: 'llm' },
        ],
      }),
    } as Response);

    const wrapper = mount(ModelSelectorWidget, {
      props: {
        modelValue: 'gemini-2.5-flash',
        baseUrl: '',
      },
    });

    await wrapper.find('.floating-trigger-btn').trigger('click');
    await wrapper.find('[data-tab="custom"]').trigger('click');
    await wrapper.find('#custom-api-base-url').setValue('http://localhost:1235/v1');

    await wrapper.find('[data-testid="discover-models-btn"]').trigger('click');
    await flushPromises();

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/models/discover',
      expect.objectContaining({ method: 'POST' })
    );

    const options = wrapper.findAll('.discovered-model-option');
    expect(options).toHaveLength(2);
    expect(options[0].text()).toContain('google/gemma-4-e2b');
    expect(options[0].text()).toContain('運作中');

    await options[1].trigger('click');
    expect((wrapper.find('#custom-model-id').element as HTMLInputElement).value).toBe('google/gemma-4-12b-qat');

    await wrapper.find('.apply-custom-btn').trigger('click');
    expect(wrapper.emitted('update:baseUrl')).toEqual([['http://localhost:1235/v1']]);
    expect(wrapper.emitted('update:modelValue')).toEqual([['google/gemma-4-12b-qat']]);
  });

  it('先點範本再搜尋模型時，若範本不在來源清單中會自動切換為運作中的非 Embedding 模型', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true,
      json: async () => ({
        base_url: 'http://127.0.0.1:11434/v1',
        models: [
          { id: 'nomic-embed-text:latest', status: 'available', model_type: 'embeddings' },
          { id: 'llama3.2:latest', status: 'running', model_type: 'llm' },
        ],
      }),
    } as Response);

    const wrapper = mount(ModelSelectorWidget, {
      props: {
        modelValue: 'gemini-2.5-flash',
        baseUrl: '',
      },
    });

    await wrapper.find('.floating-trigger-btn').trigger('click');
    await wrapper.find('[data-tab="custom"]').trigger('click');
    // 先套用 Ollama 範本（預設填入 qwen2.5:14b）
    await wrapper.findAll('.preset-chip')[0].trigger('click');
    expect((wrapper.find('#custom-model-id').element as HTMLInputElement).value).toBe('qwen2.5:14b');

    await wrapper.find('[data-testid="discover-models-btn"]').trigger('click');
    await flushPromises();

    expect((wrapper.find('#custom-model-id').element as HTMLInputElement).value).toBe('llama3.2:latest');
  });
});
