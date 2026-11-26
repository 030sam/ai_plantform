import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import KeysView from '../KeysView.vue';

function jsonResp(data: any, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => data,
    text: async () => JSON.stringify(data),
  } as Response;
}

describe('KeysView.vue (單價管理與 allow_unknown_price)', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('可載入並新增、刪除模型單價 (P1-26) 及切換付費金鑰 allow_unknown_price (P1-25)', async () => {
    const keysData = [
      {
        id: 1,
        alias: 'Anthropic 付費',
        provider: 'anthropic',
        key_last4: '5678',
        base_url: null,
        billing_mode: 'paid',
        allow_unknown_price: false,
        limits: { soft_usd: 3, hard_usd: 5 },
        is_deleted: false,
        created_at: '2026-11-25T10:00:00Z',
      },
    ];
    let pricingData = [
      {
        id: 10,
        provider: 'anthropic',
        model: 'claude-3-5-sonnet',
        input_price_per_m: 3.0,
        output_price_per_m: 15.0,
        source_note: '官方定價頁',
        updated_at: '2026-11-25T10:00:00Z',
      },
    ];

    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();

      if (url === '/api/keys' && method === 'GET') {
        return jsonResp(keysData);
      }
      if (url === '/api/pricing' && method === 'GET') {
        return jsonResp(pricingData);
      }
      if (url === '/api/keys/1' && method === 'PATCH') {
        const body = JSON.parse(String(init?.body || '{}'));
        keysData[0].allow_unknown_price = Boolean(body.allow_unknown_price);
        return jsonResp(keysData[0]);
      }
      if (url.startsWith('/api/pricing/') && method === 'PUT') {
        const body = JSON.parse(String(init?.body || '{}'));
        const model = decodeURIComponent(url.replace('/api/pricing/', ''));
        const newRow = {
          id: 11,
          provider: body.provider,
          model,
          input_price_per_m: body.input_price_per_m,
          output_price_per_m: body.output_price_per_m,
          source_note: body.source_note,
          updated_at: '2026-11-26T10:00:00Z',
        };
        pricingData = [newRow, ...pricingData];
        return jsonResp(newRow);
      }
      if (url === '/api/pricing/10' && method === 'DELETE') {
        pricingData = pricingData.filter(p => p.id !== 10);
        return jsonResp({}, 204);
      }
      return jsonResp({}, 404);
    });

    const wrapper = mount(KeysView);
    await flushPromises();

    // 1. 驗證初始單價清單顯示
    expect(wrapper.text()).toContain('模型單價管理');
    expect(wrapper.text()).toContain('claude-3-5-sonnet');

    // 2. 驗證 paid 金鑰的 allow_unknown_price 切換會發出 PATCH /api/keys/1
    const allowCheckbox = wrapper.find('.paid-key-options input[type="checkbox"]');
    expect(allowCheckbox.exists()).toBe(true);
    await allowCheckbox.trigger('change');
    await flushPromises();

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/keys/1',
      expect.objectContaining({
        method: 'PATCH',
        body: JSON.stringify({ allow_unknown_price: true }),
      })
    );

    // 3. 驗證新增模型單價 PUT /api/pricing/{model}
    const pricingInputs = wrapper.findAll('.pricing-form-row input');
    await pricingInputs[0].setValue('claude-sonnet-5-5');
    await pricingInputs[1].setValue('4.5');
    await pricingInputs[2].setValue('18');
    await pricingInputs[3].setValue('2026-11-26 官方確認');
    await wrapper.find('.pricing-form-row button.confirm-btn').trigger('click');
    await flushPromises();

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/pricing/claude-sonnet-5-5',
      expect.objectContaining({ method: 'PUT' })
    );
    expect(wrapper.text()).toContain('claude-sonnet-5-5');

    // 4. 驗證刪除單價 DELETE /api/pricing/10
    const deleteButtons = wrapper.findAll('.pricing-table .delete-btn');
    await deleteButtons[1].trigger('click');
    await flushPromises();
    expect(fetchMock).toHaveBeenCalledWith('/api/pricing/10', expect.objectContaining({ method: 'DELETE' }));
  });
});
