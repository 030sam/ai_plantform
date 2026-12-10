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

  it('建立對話會切過去並重設畫面，但送出第一則訊息前不顯示在左側清單（D-057）', async () => {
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
    expect(c.sidebarConversations.value.map((x: any) => x.id)).toEqual([8]);
    expect(deps.resetConversationUi).toHaveBeenCalled();
    expect(deps.clearGlobalError).toHaveBeenCalled();
  });

  it('按「新增對話」只回到空白畫面，不呼叫後端、之後載入清單也不自動跳回舊對話（D-057）', async () => {
    const fetchSpy = mockFetch({
      'GET /api/conversations': () => jsonResponse([{ id: 8, title: '舊' }]),
      'GET /api/conversations/8/messages': () => jsonResponse([]),
    });
    const deps = makeDeps();
    const c = useConversations(deps);
    await c.loadConversations();
    await vi.waitFor(() => expect(deps.activeConvId.value).toBe(8));
    fetchSpy.mockClear();

    c.startNewConversation();
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(deps.activeConvId.value).toBeNull();
    expect(c.activeConvTitle.value).toBe('新對話');
    expect(deps.resetConversationUi).toHaveBeenCalled();
    expect(c.sidebarConversations.value.map((x: any) => x.id)).toEqual([8]);

    // 例如背景對話完成時重新載入清單：仍停在空白畫面
    await c.loadConversations();
    expect(deps.activeConvId.value).toBeNull();
  });

  it('第一則訊息送出後顯示在左側清單，標題用後端產生的標題（D-057）', async () => {
    let list: any[] = [{ id: 8, title: '舊' }];
    mockFetch({
      'POST /api/conversations': () => {
        list = [{ id: 10, title: '新對話' }, ...list];
        return jsonResponse({ id: 10, title: '新對話' });
      },
      'GET /api/conversations': () => jsonResponse(list),
      'GET /api/conversations/10/messages': () => jsonResponse([]),
    });
    const deps = makeDeps({ activeConvId: ref<number | null>(8) });
    const c = useConversations(deps);
    await c.createNewConversation();
    expect(c.sidebarConversations.value.some((x: any) => x.id === 10)).toBe(false);

    // 後端在寫入第一則訊息時依內容命名
    list = [{ id: 10, title: '幫我規劃東京三天行程' }, { id: 8, title: '舊' }];
    await c.revealConversation(10);
    expect(c.sidebarConversations.value.map((x: any) => x.id)).toEqual([10, 8]);
    expect(c.sidebarConversations.value[0].title).toBe('幫我規劃東京三天行程');
    expect(c.activeConvTitle.value).toBe('幫我規劃東京三天行程');
  });

  it('隱藏中的對話被後端改名後（例如生圖、PDF 功能），重新載入清單就會顯示（D-057）', async () => {
    let list: any[] = [];
    mockFetch({
      'POST /api/conversations': () => {
        list = [{ id: 11, title: '新對話' }];
        return jsonResponse({ id: 11, title: '新對話' });
      },
      'GET /api/conversations': () => jsonResponse(list),
      'GET /api/conversations/11/messages': () => jsonResponse([]),
    });
    const c = useConversations(makeDeps());
    await c.createNewConversation();
    expect(c.sidebarConversations.value).toHaveLength(0);
    list = [{ id: 11, title: '一隻在月球上的貓' }];
    await c.loadConversations();
    expect(c.sidebarConversations.value.map((x: any) => x.id)).toEqual([11]);
  });

  it('後端不列出沒有訊息的新對話時，這次建立的隱藏對話仍保留在本機、不顯示在左側（D-063）', async () => {
    mockFetch({
      'POST /api/conversations': () => jsonResponse({ id: 12, title: '新對話', mode_id: 3 }),
      // 後端清單不含還沒有訊息的「新對話」
      'GET /api/conversations': () => jsonResponse([{ id: 8, title: '舊' }]),
      'GET /api/conversations/12/messages': () => jsonResponse([]),
    });
    const deps = makeDeps({ activeConvId: ref<number | null>(8) });
    const c = useConversations(deps);
    await c.createNewConversation();
    await c.loadConversations();
    await c.loadConversations();
    expect(deps.activeConvId.value).toBe(12);
    expect(c.conversations.value.map((x: any) => x.id)).toEqual([12, 8]);
    expect(c.conversations.value[0].mode_id).toBe(3);
    expect(c.sidebarConversations.value.map((x: any) => x.id)).toEqual([8]);
    expect(c.activeConvTitle.value).toBe('新對話');
  });

  it('重新整理後，上次附了檔案但沒送出的空白對話不會出現在清單（D-063）', async () => {
    // 模擬重新整理：還原的對話 id 指向後端不列出的空白對話，清單只有舊對話
    mockFetch({
      'GET /api/conversations': () => jsonResponse([{ id: 8, title: '舊' }]),
      'GET /api/conversations/8/messages': () => jsonResponse([]),
    });
    const deps = makeDeps();
    const c = useConversations(deps);
    await c.loadConversations();
    await vi.waitFor(() => expect(deps.activeConvId.value).toBe(8));
    expect(c.sidebarConversations.value.map((x: any) => x.id)).toEqual([8]);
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
