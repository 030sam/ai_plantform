import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import ThinkingSettingsPanel from '../ThinkingSettingsPanel.vue';
import ModelSelectorWidget from '../ModelSelectorWidget.vue';
import { clearThinkingCatalogCache } from '../../api/thinking';

/**
 * T-72-F2（D-072）：
 * - 模型選擇清單標示每個模型「可思考／固定思考／不可思考」；自架搜尋到的模型逐一查詢
 * - 模式設定頁「思考模式設定」：雲端會思考的模型可勾「強制使用思考」，不會思考的不能勾；
 *   自架模型可輸入名稱強制開啟／取消；對話室提示帶來的模型名稱會自動填入
 */

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

let catalog: any[] = [];
let forced = { cloud: [] as string[], self_hosted: [] as string[] };
let puts: any[] = [];

beforeEach(() => {
  clearThinkingCatalogCache();
  sessionStorage.clear();
  puts = [];
  forced = { cloud: [], self_hosted: [] };
  catalog = [
    { model: 'gemini-2.5-flash', supports_thinking: true, can_disable: true, forced: false, off_effect: 'minimum' },
    { model: 'gemini-2.0-flash', supports_thinking: false, can_disable: true, forced: false, off_effect: 'off' },
    { model: 'claude-opus-5-5', supports_thinking: true, can_disable: false, forced: false, off_effect: 'locked' },
    { model: 'claude-opus-4-8', supports_thinking: true, can_disable: true, forced: false, off_effect: 'off' },
  ];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method || 'GET').toUpperCase();
    if (url === '/api/thinking-models/catalog') return json({ models: catalog });
    if (url === '/api/thinking-models/forced' && method === 'GET') return json(forced);
    if (url === '/api/thinking-models/forced' && method === 'PUT') {
      const body = JSON.parse(String(init?.body));
      puts.push(body);
      const list = forced[body.scope as 'cloud' | 'self_hosted'].filter(m => m !== body.model);
      if (body.force) list.push(body.model);
      forced = { ...forced, [body.scope]: list };
      catalog = catalog.map(item =>
        body.scope === 'cloud' && item.model === body.model
          ? { ...item, forced: body.force, can_disable: !body.force, off_effect: body.force ? 'locked' : 'off' }
          : item
      );
      return json(forced);
    }
    if (url.startsWith('/api/thinking-models/check?')) {
      const model = new URLSearchParams(url.split('?')[1]).get('model');
      return json({
        model,
        supports_thinking: model === 'qwen3:8b',
        can_disable: true,
        source: model === 'qwen3:8b' ? 'ollama' : 'unknown',
        custom_endpoint: true,
        forced: false,
        off_effect: 'off',
      });
    }
    if (url === '/api/models/discover') {
      return json({
        models: [
          { id: 'qwen3:8b', status: 'running', model_type: 'llm' },
          { id: 'llama3.2:latest', status: 'available', model_type: 'llm' },
          { id: 'nomic-embed-text', status: 'available', model_type: 'embeddings' },
        ],
      });
    }
    return json({});
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('ModelSelectorWidget.vue 思考標示（D-072）', () => {
  it('雲端模型卡片標示能不能思考', async () => {
    const wrapper = mount(ModelSelectorWidget, { props: { modelValue: 'gemini-2.5-flash', baseUrl: '' } });
    await wrapper.find('.floating-trigger-btn').trigger('click');
    await flushPromises();
    const chips = wrapper.findAll('[data-testid="model-thinking-chip"]').map(c => c.text());
    expect(chips.some(t => t.includes('可思考'))).toBe(true);
    expect(chips.some(t => t.includes('不可思考'))).toBe(true);
  });

  it('自架搜尋到的模型逐一查詢，Embedding 不查', async () => {
    const wrapper = mount(ModelSelectorWidget, { props: { modelValue: 'gemini-2.5-flash', baseUrl: '' } });
    await wrapper.find('.floating-trigger-btn').trigger('click');
    await wrapper.find('[data-tab="custom"]').trigger('click');
    await wrapper.find('#custom-api-base-url').setValue('http://127.0.0.1:11434/v1');
    await wrapper.find('[data-testid="discover-models-btn"]').trigger('click');
    await flushPromises();
    const chips = wrapper.findAll('[data-testid="discovered-thinking-chip"]').map(c => c.text());
    expect(chips).toHaveLength(2);
    expect(chips[0]).toContain('可思考');
    expect(chips[1]).toContain('未偵測到思考');
  });
});

describe('ThinkingSettingsPanel.vue（D-072）', () => {
  it('雲端：會思考的可勾強制，不會思考與本來就固定思考的不能勾', async () => {
    const wrapper = mount(ThinkingSettingsPanel);
    await flushPromises();
    const row = (id: string) => wrapper.find(`[data-testid="thinking-cloud-row"][data-model="${id}"]`);
    expect(row('gemini-2.0-flash').text()).toContain('不可思考');
    expect(row('gemini-2.0-flash').find('input').attributes('disabled')).toBeDefined();
    expect(row('claude-opus-5-5').find('input').attributes('disabled')).toBeDefined();
    expect(row('gemini-2.5-flash').text()).toContain('降到最低思考量');

    const box = row('claude-opus-4-8').find('input');
    expect(box.attributes('disabled')).toBeUndefined();
    (box.element as HTMLInputElement).checked = true;
    await box.trigger('change');
    await flushPromises();
    expect(puts).toEqual([{ model: 'claude-opus-4-8', scope: 'cloud', force: true }]);
    expect(row('claude-opus-4-8').text()).toContain('強制思考');
  });

  it('自架：輸入名稱強制開啟、可取消；對話室提示帶來的名稱自動填入', async () => {
    sessionStorage.setItem('ai_platform_thinking_settings_prefill', 'my-llama');
    const wrapper = mount(ThinkingSettingsPanel);
    await flushPromises();
    const input = wrapper.find('[data-testid="thinking-self-hosted-input"]');
    expect((input.element as HTMLInputElement).value).toBe('my-llama');
    expect(sessionStorage.getItem('ai_platform_thinking_settings_prefill')).toBeNull();

    await wrapper.find('[data-testid="thinking-self-hosted-add"]').trigger('click');
    await flushPromises();
    expect(puts[0]).toEqual({ model: 'my-llama', scope: 'self_hosted', force: true });
    const items = wrapper.findAll('[data-testid="thinking-self-hosted-item"]');
    expect(items).toHaveLength(1);
    expect(items[0].text()).toContain('my-llama');

    await items[0].find('button').trigger('click');
    await flushPromises();
    expect(puts[1]).toEqual({ model: 'my-llama', scope: 'self_hosted', force: false });
    expect(wrapper.findAll('[data-testid="thinking-self-hosted-item"]')).toHaveLength(0);
  });

  it('沒輸入名稱時提示，不送出', async () => {
    const wrapper = mount(ThinkingSettingsPanel);
    await flushPromises();
    await wrapper.find('[data-testid="thinking-self-hosted-add"]').trigger('click');
    expect(wrapper.find('[data-testid="thinking-settings-error"]').text()).toContain('請輸入自架模型名稱');
    expect(puts).toHaveLength(0);
  });
});
