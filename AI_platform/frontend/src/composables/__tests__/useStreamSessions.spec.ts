import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { ref } from 'vue';
import { useStreamSessions, STREAM_THROTTLE_MS } from '../useStreamSessions';
import { useConvBanners } from '../useConvBanners';

// P-12 第 1 次：ChatView 抽出的串流 session 與橫幅 composable 單元測試（純前端，不連網）

const userMsg = { role: 'user', content: 'hi' } as any;

describe('useStreamSessions', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('只反映目前對話的串流狀態', () => {
    const activeConvId = ref<number | null>(1);
    const s = useStreamSessions(activeConvId);
    s.startStreamSession(2, { modelName: 'm', isPdfRunning: false, pendingUserMsg: userMsg });
    expect(s.isStreaming.value).toBe(false);
    expect(s.streamingConvIds.value).toEqual([2]);
    activeConvId.value = 2;
    expect(s.isStreaming.value).toBe(true);
    expect(s.activeStream.value?.modelName).toBe('m');
  });

  it('文字以節流方式更新，finish 時立即補齊並結束', () => {
    const activeConvId = ref<number | null>(1);
    const s = useStreamSessions(activeConvId);
    s.startStreamSession(1, { modelName: 'm', isPdfRunning: true, pendingUserMsg: userMsg });
    s.appendChunkToSession(1, 'Hel');
    s.appendChunkToSession(1, 'lo');
    expect(s.displayedText.value).toBe('');
    vi.advanceTimersByTime(STREAM_THROTTLE_MS + 10);
    expect(s.displayedText.value).toBe('Hello');
    s.appendChunkToSession(1, ' World');
    expect(s.finishStreamSession(1)).toBe('Hello World');
    expect(s.isStreaming.value).toBe(false);
    expect(s.isPdfRunning.value).toBe(false);
    // 結束後不再接受新文字
    s.appendChunkToSession(1, '!');
    vi.advanceTimersByTime(STREAM_THROTTLE_MS + 10);
    expect(s.displayedText.value).toBe('Hello World');
  });

  it('releaseStreamSession 只清掉同一個 session，不誤刪新開始的串流', () => {
    const s = useStreamSessions(ref<number | null>(1));
    const first = s.startStreamSession(1, { modelName: 'a', isPdfRunning: false, pendingUserMsg: userMsg });
    const second = s.startStreamSession(1, { modelName: 'b', isPdfRunning: false, pendingUserMsg: userMsg });
    s.releaseStreamSession(1, first);
    expect(s.streamSessions.value[1]).toBe(second);
    s.releaseStreamSession(1, second);
    expect(s.streamSessions.value[1]).toBeUndefined();
    expect(second.abortController.signal.aborted).toBe(false);
  });

  it('removeStreamSession 會中止請求並移除', () => {
    const s = useStreamSessions(ref<number | null>(1));
    const sess = s.startStreamSession(1, { modelName: 'a', isPdfRunning: false, pendingUserMsg: userMsg });
    s.removeStreamSession(1);
    expect(sess.abortController.signal.aborted).toBe(true);
    expect(s.streamSessions.value[1]).toBeUndefined();
  });

  it('abortActiveStream 只中止目前對話', () => {
    const activeConvId = ref<number | null>(1);
    const s = useStreamSessions(activeConvId);
    const a = s.startStreamSession(1, { modelName: 'a', isPdfRunning: false, pendingUserMsg: userMsg });
    const b = s.startStreamSession(2, { modelName: 'b', isPdfRunning: false, pendingUserMsg: userMsg });
    s.abortActiveStream();
    expect(a.abortController.signal.aborted).toBe(true);
    expect(b.abortController.signal.aborted).toBe(false);
  });

  it('clearAllFlushTimers 清掉計時器，不中止串流', () => {
    const s = useStreamSessions(ref<number | null>(1));
    const sess = s.startStreamSession(1, { modelName: 'a', isPdfRunning: false, pendingUserMsg: userMsg });
    s.appendChunkToSession(1, 'x');
    expect(sess.flushTimer).not.toBeNull();
    s.clearAllFlushTimers();
    expect(sess.flushTimer).toBeNull();
    expect(sess.abortController.signal.aborted).toBe(false);
  });
});

describe('useConvBanners', () => {
  it('錯誤橫幅依對話分開，沒有對話時用全域橫幅', () => {
    const activeConvId = ref<number | null>(null);
    const b = useConvBanners(activeConvId);
    b.setConvError(null, '全域錯誤');
    expect(b.errorBanner.value).toBe('全域錯誤');
    b.setConvError(1, '對話 1 錯誤');
    activeConvId.value = 2;
    expect(b.errorBanner.value).toBe('全域錯誤');
    activeConvId.value = 1;
    expect(b.errorBanner.value).toBe('對話 1 錯誤');
    b.clearActiveError();
    expect(b.errorBanner.value).toBe('');
    expect(b.globalErrorBanner.value).toBe('');
  });

  it('警告橫幅只屬於指定對話', () => {
    const activeConvId = ref<number | null>(1);
    const b = useConvBanners(activeConvId);
    b.setConvWarning(null, '不會顯示');
    expect(b.warningBanner.value).toBe('');
    b.setConvWarning(1, '警告');
    expect(b.warningBanner.value).toBe('警告');
    activeConvId.value = 2;
    expect(b.warningBanner.value).toBe('');
    activeConvId.value = 1;
    b.clearActiveWarning();
    expect(b.warningBanner.value).toBe('');
  });
});
