import { describe, it, expect, vi, afterEach } from 'vitest';
import { ref } from 'vue';
import { useConversations } from '../useConversations';

// P-12 第 3 次：ChatView 抽出的對話清單 composable 單元測試（fetch 以 mock 取代，不連網）

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function makeDeps(overrides: Record<string, any> = {}) {
  return {
    activeConvId: ref<number | null>(null),
    getStreamSession: vi.fn(() => undefined),
    clearGlobalError: vi.fn(),
    resetConversationUi: vi.fn(),
    onConversationDeleted: vi.fn(),
    onActiveMessagesLoaded: vi.fn(),
    ...overrides,
  };
}

/** 依 method + url 回傳假資料 */
function mockFetch(routes: Record<string, () => Response>) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    const key = `${(init?.method || 'GET').toUpperCase()} ${String(input)}`;
    const handler = routes[key];
    if (!handler) throw new Error(`未預期的請求：${key}`);
    return handler();
  });
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe('useConversations', () => {
  it('載入清單後自動選第一個對話並載入訊息', async () => {
    mockFetch({
      'GET /api/conversations': () => jsonResponse([{ id: 3, title: 'A' }, { id: 4, title: 'B' }]),
      'GET /api/conversations/3/messages': () => jsonResponse([{ id: 1, role: 'user', content: 'hi' }]),
    });
    const deps = makeDeps();
    const c = useConversations(deps);
    await c.loadConversations();
    await vi.waitFor(() => expect(c.messages.value).toHaveLength(1));
    expect(deps.activeConvId.value).toBe(3);
    expect(c.activeConvTitle.value).toBe('A');
    expect(deps.resetConversationUi).toHaveBeenCalledTimes(1);
    expect(deps.onActiveMessagesLoaded).toHaveBeenCalled();
  });

  it('切到同一個對話不重設 PDF 面板', async () => {
    mockFetch({ 'GET /api/conversations/5/messages': () => jsonResponse([]) });
    const deps = makeDeps({ activeConvId: ref<number | null>(5) });
    const c = useConversations(deps);
    await c.selectConversation(5);
    expect(deps.resetConversationUi).not.toHaveBeenCalled();
    expect(deps.clearGlobalError).toHaveBeenCalled();
  });

  it('串流中的對話重新載入時，保留尚未寫入的使用者訊息並去掉佔位回覆', async () => {
    mockFetch({
      'GET /api/conversations/6/messages': () =>
        jsonResponse([
          { id: 1, role: 'user', content: '舊' },
          { id: 99, role: 'assistant', content: '' },
        ]),
    });
    const pending = { id: -1, role: 'user', content: '新問題' };
    const deps = makeDeps({
      activeConvId: ref<number | null>(6),
      getStreamSession: vi.fn(() => ({
        isStreaming: true,
        pendingUserMsg: pending,
        receivedMeta: { assistant_message_id: 99, user_message_id: null },
      })),
    });
    const c = useConversations(deps);
    await c.reloadConversationMessages(6);
    expect(c.messagesByConv.value[6].map((m: any) => m.id)).toEqual([1, -1]);
  });

  it('較慢的舊請求回來時不覆蓋較新的結果', async () => {
    let resolveFirst: (r: Response) => void = () => {};
    let call = 0;
    vi.spyOn(globalThis, 'fetch').mockImplementation(() => {
      call++;
      if (call === 1) return new Promise<Response>(r => { resolveFirst = r; });
      return Promise.resolve(jsonResponse([{ id: 2, role: 'user', content: '新' }]));
    });
    const c = useConversations(makeDeps({ activeConvId: ref<number | null>(7) }));
    const first = c.reloadConversationMessages(7);
    await c.reloadConversationMessages(7);
    resolveFirst(jsonResponse([{ id: 1, role: 'user', content: '舊' }]));
    await first;
    expect(c.messagesByConv.value[7].map((m: any) => m.id)).toEqual([2]);
  });

  it('新增對話會切過去、放到清單最前面並重設畫面', async () => {
    mockFetch({
      'POST /api/conversations': () => jsonResponse({ id: 10, title: '新對話' }),
      'GET /api/conversations': () => jsonResponse([{ id: 8, title: '舊' }]),
      'GET /api/conversations/10/messages': () => jsonResponse([]),
    });
    const deps = makeDeps({ activeConvId: ref<number | null>(8) });
    const c = useConversations(deps);
    await c.createNewConversation();
    expect(deps.activeConvId.value).toBe(10);
    expect(c.conversations.value[0].id).toBe(10);
    expect(deps.resetConversationUi).toHaveBeenCalled();
    expect(deps.clearGlobalError).toHaveBeenCalled();
  });

  it('刪除目前對話會清掉它的狀態並切到下一個', async () => {
    mockFetch({
      'DELETE /api/conversations/1': () => new Response(null, { status: 204 }),
      'GET /api/conversations/2/messages': () => jsonResponse([]),
    });
    const deps = makeDeps({ activeConvId: ref<number | null>(1) });
    const c = useConversations(deps);
    c.conversations.value = [{ id: 1, title: 'A' }, { id: 2, title: 'B' }] as any;
    c.messagesByConv.value = { 1: [{ id: 5 } as any] };
    await c.deleteConversation(1);
    expect(deps.onConversationDeleted).toHaveBeenCalledWith(1);
    expect(c.messagesByConv.value[1]).toBeUndefined();
    expect(deps.activeConvId.value).toBe(2);
    expect(c.activeConvTitle.value).toBe('B');
  });

  it('刪除最後一個對話後回到空白狀態', async () => {
    mockFetch({ 'DELETE /api/conversations/1': () => new Response(null, { status: 204 }) });
    const deps = makeDeps({ activeConvId: ref<number | null>(1) });
    const c = useConversations(deps);
    c.conversations.value = [{ id: 1, title: 'A' }] as any;
    await c.deleteConversation(1);
    expect(deps.activeConvId.value).toBeNull();
    expect(c.activeConvTitle.value).toBe('新對話');
  });

  it('改名會更新目前標題', async () => {
    mockFetch({
      'PATCH /api/conversations/1': () => jsonResponse({ id: 1, title: '改好了' }),
      'GET /api/conversations': () => jsonResponse([{ id: 1, title: '改好了' }]),
    });
    const deps = makeDeps({ activeConvId: ref<number | null>(1) });
    const c = useConversations(deps);
    c.conversations.value = [{ id: 1, title: '舊名' }] as any;
    await c.renameConversation(1, '改好了');
    expect(c.activeConvTitle.value).toBe('改好了');
    expect(c.conversations.value[0].title).toBe('改好了');
  });

  it('appendConvMessage 只加到指定對話', () => {
    const c = useConversations(makeDeps({ activeConvId: ref<number | null>(1) }));
    c.appendConvMessage(2, { id: 1, role: 'user', content: 'x' } as any);
    expect(c.messages.value).toEqual([]);
    expect(c.messagesByConv.value[2]).toHaveLength(1);
  });
});
