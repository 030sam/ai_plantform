import { describe, it, expect, vi, afterEach } from 'vitest';
import { ref, nextTick } from 'vue';
import { isPageReload, restoredValue, RESTORE_CONV_KEY } from '../pageRestore';
import { useConversations } from '../../composables/useConversations';

/**
 * 重新整理還原（PO 2026-12-05）：重新整理回到上次的對話；重新開啟從首頁開始
 */

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function mockNavigation(type: string | null) {
  vi.spyOn(performance, 'getEntriesByType').mockImplementation(((kind: string) =>
    kind === 'navigation' && type ? [{ type } as unknown as PerformanceEntry] : []) as any);
}

function makeDeps() {
  return {
    activeConvId: ref<number | null>(null),
    getStreamSession: vi.fn(() => undefined),
    clearGlobalError: vi.fn(),
    resetConversationUi: vi.fn(),
    onConversationDeleted: vi.fn(),
    onActiveMessagesLoaded: vi.fn(),
  };
}

function mockConversationsFetch() {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url === '/api/conversations') return jsonResponse([{ id: 3, title: 'A' }, { id: 4, title: 'B' }]);
    if (/^\/api\/conversations\/\d+\/messages$/.test(url)) return jsonResponse([]);
    throw new Error(`未預期的請求：${url}`);
  });
}

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
});

describe('pageRestore 重新整理還原', () => {
  it('只有重新整理才讀回記下的值', () => {
    sessionStorage.setItem(RESTORE_CONV_KEY, '4');
    mockNavigation('navigate');
    expect(isPageReload()).toBe(false);
    expect(restoredValue(RESTORE_CONV_KEY)).toBeNull();

    vi.restoreAllMocks();
    mockNavigation('reload');
    expect(isPageReload()).toBe(true);
    expect(restoredValue(RESTORE_CONV_KEY)).toBe('4');
  });

  it('重新整理時回到上次的對話，並記下目前的對話', async () => {
    sessionStorage.setItem(RESTORE_CONV_KEY, '4');
    mockNavigation('reload');
    mockConversationsFetch();
    const deps = makeDeps();
    const c = useConversations(deps);
    await c.loadConversations();
    expect(deps.activeConvId.value).toBe(4);

    await c.selectConversation(3);
    await nextTick();
    expect(sessionStorage.getItem(RESTORE_CONV_KEY)).toBe('3');
  });

  it('重新開啟（不是重新整理）時從第一個對話開始', async () => {
    sessionStorage.setItem(RESTORE_CONV_KEY, '4');
    mockNavigation('navigate');
    mockConversationsFetch();
    const deps = makeDeps();
    const c = useConversations(deps);
    await c.loadConversations();
    expect(deps.activeConvId.value).toBe(3);
  });

  it('記下的對話已被刪除時從第一個對話開始', async () => {
    sessionStorage.setItem(RESTORE_CONV_KEY, '99');
    mockNavigation('reload');
    mockConversationsFetch();
    const deps = makeDeps();
    const c = useConversations(deps);
    await c.loadConversations();
    expect(deps.activeConvId.value).toBe(3);
  });
});
