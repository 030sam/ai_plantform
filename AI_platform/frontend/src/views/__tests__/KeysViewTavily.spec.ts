import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import KeysView from '../KeysView.vue';

/**
 * T-F-G（D-050）：金鑰管理新增 Tavily 金鑰
 * - 供應商選 Tavily 時不顯示自架網址與費用模式，並說明用途
 * - 送出時 base_url 為 null、billing_mode 一律 free
 * - 清單上的 Tavily 金鑰標示「只用於網頁搜尋」
 */

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

describe('KeysView.vue Tavily 金鑰（D-050）', () => {
  let posted: any[] = [];
  let keysData: any[] = [];

  beforeEach(() => {
    vi.restoreAllMocks();
    posted = [];
    keysData = [];
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      if (url === '/api/keys' && method === 'GET') return json(keysData);
      if (url === '/api/keys' && method === 'POST') {
        const body = JSON.parse(String(init?.body));
        posted.push(body);
        const created = {
          id: 3,
          alias: body.alias,
          provider: body.provider,
          key_last4: '2222',
          base_url: null,
          billing_mode: 'free',
          allow_unknown_price: false,
          limits: {},
          is_deleted: false,
          created_at: '2026-12-02T10:00:00Z',
        };
        keysData = [created];
        return json(created, 201);
      }
      if (url === '/api/pricing') return json([]);
      return json({});
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('選 Tavily 時隱藏網址與費用模式，送出 base_url=null、billing_mode=free，清單標示只用於搜尋', async () => {
    const wrapper = mount(KeysView);
    await flushPromises();

    await wrapper.find('.add-btn').trigger('click');
    const providerSelect = wrapper.findAll('.modal select')[0];
    expect(wrapper.find('input[type="url"]').exists()).toBe(true);

    await providerSelect.setValue('tavily');
    expect(wrapper.find('[data-testid="tavily-note"]').text()).toContain('不能用來對話');
    expect(wrapper.find('input[type="url"]').exists()).toBe(false);
    expect(wrapper.findAll('.modal select')).toHaveLength(1); // 費用模式選單隱藏
    expect(wrapper.find('input[type="password"]').attributes('placeholder')).toBe('tvly-...');

    await wrapper.find('.modal input[type="text"]').setValue('Tavily 免費');
    await wrapper.find('input[type="password"]').setValue('tvly-dev-abcdefg1234562222');
    await wrapper.find('.confirm-btn').trigger('click');
    await flushPromises();

    expect(posted).toHaveLength(1);
    expect(posted[0].provider).toBe('tavily');
    expect(posted[0].base_url).toBeNull();
    expect(posted[0].billing_mode).toBe('free');
    expect(posted[0].hard_limit_usd).toBeNull();

    expect(wrapper.find('[data-testid="tavily-key-notice"]').text()).toContain('只用於網頁搜尋');
    expect(wrapper.html()).not.toContain('tvly-dev-abcdefg');
  });
});
