import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import KeysView from '../KeysView.vue';

// D-034 修正：<input type="number"> 的 v-model 會回傳 number，解析函式不可直接呼叫 .trim()
function jsonResp(data: any, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => data,
    text: async () => JSON.stringify(data),
  } as Response;
}

describe('KeysView.vue 數字輸入欄位（金額上限與單價）', () => {
  let putBodies: any[] = [];
  let postBodies: any[] = [];

  beforeEach(() => {
    vi.restoreAllMocks();
    putBodies = [];
    postBodies = [];
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      if (url === '/api/keys' && method === 'GET') return jsonResp([]);
      if (url === '/api/pricing' && method === 'GET') return jsonResp([]);
      if (url === '/api/keys' && method === 'POST') {
        postBodies.push(JSON.parse(String(init?.body || '{}')));
        return jsonResp({ id: 1 }, 201);
      }
      if (url.startsWith('/api/pricing/') && method === 'PUT') {
        putBodies.push(JSON.parse(String(init?.body || '{}')));
        return jsonResp({ id: 1 });
      }
      return jsonResp({}, 404);
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('新增付費金鑰時，數字型上限欄位可正常送出，不出現 trim 錯誤', async () => {
    const wrapper = mount(KeysView);
    await flushPromises();

    await wrapper.find('button.add-btn').trigger('click');
    await wrapper.find('.modal input[placeholder="別名"]').setValue('Claude 付費');
    const billingSelect = wrapper
      .findAll('.modal select')
      .find(sel => sel.find('option[value="paid"]').exists());
    expect(billingSelect).toBeTruthy();
    await billingSelect!.setValue('paid');

    const tokenInputs = wrapper.findAll('.modal input[placeholder="留空不設限"]');
    await tokenInputs[0].setValue(1000);
    // 第二個 Token 上限留空
    await wrapper.find('.modal input[placeholder="例如 3"]').setValue(3);
    await wrapper.find('.modal input[placeholder="例如 5"]').setValue(5.5);
    await wrapper.find('.modal input[type="password"]').setValue('sk-ant-test-0001');

    const saveBtn = wrapper.findAll('.modal button').find(b => b.text().includes('儲存並加密'));
    await saveBtn!.trigger('click');
    await flushPromises();

    expect(wrapper.text()).not.toContain('trim is not a function');
    expect(postBodies).toHaveLength(1);
    expect(postBodies[0]).toMatchObject({
      billing_mode: 'paid',
      soft_limit_tokens: 1000,
      hard_limit_tokens: null,
      soft_limit_usd: 3,
      hard_limit_usd: 5.5,
    });
  });

  it('單價與階梯價欄位以數字送出；必填單價留空時顯示錯誤而不是當作 0', async () => {
    const wrapper = mount(KeysView);
    await flushPromises();

    const rowInputs = wrapper.findAll('.pricing-form-row input');
    // 第一列：模型 ID、輸入、輸出、來源；第二列：階梯門檻、超過後輸入、超過後輸出
    await rowInputs[0].setValue('gemini-2.5-pro');
    await rowInputs[1].setValue(1.25);
    // 輸出單價留空
    await wrapper.find('.pricing-form-row button.confirm-btn').trigger('click');
    await flushPromises();
    expect(putBodies).toHaveLength(0);
    expect(wrapper.text()).toContain('請填入有效的模型 ID');

    await rowInputs[2].setValue(10);
    await wrapper.find('[data-testid="tier-threshold-input"]').setValue(200000);
    await rowInputs[5].setValue(2.5);
    await rowInputs[6].setValue(15);
    await wrapper.find('.pricing-form-row button.confirm-btn').trigger('click');
    await flushPromises();

    expect(wrapper.text()).not.toContain('trim is not a function');
    expect(putBodies).toHaveLength(1);
    expect(putBodies[0]).toMatchObject({
      input_price_per_m: 1.25,
      output_price_per_m: 10,
      tier_threshold_tokens: 200000,
      input_price_per_m_above: 2.5,
      output_price_per_m_above: 15,
    });
  });
});
