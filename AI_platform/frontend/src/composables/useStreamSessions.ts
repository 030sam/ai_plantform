import { ref, computed, type Ref } from 'vue';
import type { ChatMessage } from '../components/MessageHistory.vue';
import type { PdfStreamingProgress } from '../components/StreamingMessage.vue';
import type { SSEMetaData, SSEUsageData } from '../api/sse';
import type { StructuredErrorPayload } from '../api/attachments';

/**
 * 每個對話各自的串流狀態（P-12 第 1 次，自 ChatView.vue 抽出；行為不變）。
 * 一個對話同時只有一個串流 session；背景對話的串流完成後寫回原對話，不覆蓋目前畫面（D-028 多對話併發隔離）。
 */
export interface ConvStreamSession {
  convId: number;
  isStreaming: boolean;
  isPdfRunning: boolean;
  modelName: string;
  abortController: AbortController;
  pendingUserMsg: ChatMessage | null;
  displayedText: string;
  pendingBuffer: string;
  /** D-052：思考過程（直接累加，不節流；正式回答開始後畫面自動收起） */
  reasoningText: string;
  flushTimer: ReturnType<typeof setTimeout> | null;
  pdfProgress: PdfStreamingProgress | null;
  lastProgressSnapshot: Record<string, any> | null;
  receivedMeta: SSEMetaData | null;
  receivedUsage: SSEUsageData | null;
  streamErrorPayload: StructuredErrorPayload | null;
}

export interface StartStreamOptions {
  modelName: string;
  isPdfRunning: boolean;
  /** D-048：重跑／重新生成沒有新的使用者訊息，可省略 */
  pendingUserMsg?: ChatMessage | null;
  pdfProgress?: PdfStreamingProgress | null;
  lastProgressSnapshot?: Record<string, any> | null;
}

/** 串流文字節流更新間隔（約 50ms），避免高頻 delta 重繪掉幀 */
export const STREAM_THROTTLE_MS = 50;

export function useStreamSessions(activeConvId: Ref<number | null>) {
  const streamSessions = ref<Record<number, ConvStreamSession>>({});

  const activeStream = computed<ConvStreamSession | null>(() =>
    activeConvId.value !== null ? (streamSessions.value[activeConvId.value] ?? null) : null
  );
  const isStreaming = computed(() => Boolean(activeStream.value?.isStreaming));
  const isPdfRunning = computed(() => Boolean(activeStream.value?.isPdfRunning));
  const displayedText = computed(() => activeStream.value?.displayedText ?? '');
  const streamingReasoning = computed(() => activeStream.value?.reasoningText ?? '');
  const pdfStreamingProgress = computed(() => activeStream.value?.pdfProgress ?? null);
  const streamingConvIds = computed(() =>
    Object.values(streamSessions.value)
      .filter(s => s.isStreaming)
      .map(s => s.convId)
  );

  function startStreamSession(convId: number, options: StartStreamOptions): ConvStreamSession {
    const prev = streamSessions.value[convId];
    if (prev?.flushTimer) {
      clearTimeout(prev.flushTimer);
    }
    const session: ConvStreamSession = {
      convId,
      isStreaming: true,
      isPdfRunning: options.isPdfRunning,
      modelName: options.modelName,
      abortController: new AbortController(),
      pendingUserMsg: options.pendingUserMsg ?? null,
      displayedText: '',
      pendingBuffer: '',
      reasoningText: '',
      flushTimer: null,
      pdfProgress: options.pdfProgress ?? null,
      lastProgressSnapshot: options.lastProgressSnapshot ?? null,
      receivedMeta: null,
      receivedUsage: null,
      streamErrorPayload: null,
    };
    streamSessions.value = { ...streamSessions.value, [convId]: session };
    return streamSessions.value[convId];
  }

  function appendChunkToSession(convId: number, chunk: string) {
    const sess = streamSessions.value[convId];
    if (!sess || !sess.isStreaming) return;
    sess.pendingBuffer += chunk;
    if (!sess.flushTimer) {
      sess.flushTimer = setTimeout(() => {
        const cur = streamSessions.value[convId];
        if (!cur) return;
        if (cur.pendingBuffer) {
          cur.displayedText += cur.pendingBuffer;
          cur.pendingBuffer = '';
        }
        cur.flushTimer = null;
      }, STREAM_THROTTLE_MS);
    }
  }

  /** D-052：累加思考過程 */
  function appendReasoningToSession(convId: number, chunk: string) {
    const sess = streamSessions.value[convId];
    if (!sess || !sess.isStreaming || !chunk) return;
    sess.reasoningText += chunk;
  }

  function flushStreamSession(convId: number): string {
    const sess = streamSessions.value[convId];
    if (!sess) return '';
    if (sess.flushTimer) {
      clearTimeout(sess.flushTimer);
      sess.flushTimer = null;
    }
    if (sess.pendingBuffer) {
      sess.displayedText += sess.pendingBuffer;
      sess.pendingBuffer = '';
    }
    return sess.displayedText;
  }

  function finishStreamSession(convId: number): string {
    const finalText = flushStreamSession(convId);
    const sess = streamSessions.value[convId];
    if (sess) {
      sess.isStreaming = false;
      sess.isPdfRunning = false;
      sess.pdfProgress = null;
    }
    return finalText;
  }

  /** 移除並中止該對話的串流（例如刪除對話時）。 */
  function removeStreamSession(convId: number) {
    const sess = streamSessions.value[convId];
    if (sess) {
      if (sess.flushTimer) {
        clearTimeout(sess.flushTimer);
      }
      try {
        sess.abortController.abort();
      } catch {
        // ignore
      }
      const { [convId]: _, ...rest } = streamSessions.value;
      streamSessions.value = rest;
    }
  }

  /**
   * 串流結束時清掉 session，但只在它仍是同一個 session 時才清
   * （同一對話若已開始新的串流，不可誤刪新的 session）。不中止請求。
   */
  function releaseStreamSession(convId: number, session: ConvStreamSession) {
    if (streamSessions.value[convId] === session) {
      const { [convId]: _, ...rest } = streamSessions.value;
      streamSessions.value = rest;
    }
  }

  /** 中止目前對話的串流（「停止生成」按鈕）。 */
  function abortActiveStream() {
    if (activeConvId.value === null) return;
    const sess = streamSessions.value[activeConvId.value];
    if (sess) {
      sess.abortController.abort();
    }
  }

  /** 元件卸載時清掉所有節流計時器；串流本身維持背景完成並寫入資料庫（D-031 P-25）。 */
  function clearAllFlushTimers() {
    for (const sess of Object.values(streamSessions.value)) {
      if (sess.flushTimer) {
        clearTimeout(sess.flushTimer);
        sess.flushTimer = null;
      }
    }
  }

  return {
    streamSessions,
    activeStream,
    isStreaming,
    isPdfRunning,
    displayedText,
    streamingReasoning,
    pdfStreamingProgress,
    streamingConvIds,
    startStreamSession,
    appendChunkToSession,
    appendReasoningToSession,
    flushStreamSession,
    finishStreamSession,
    removeStreamSession,
    releaseStreamSession,
    abortActiveStream,
    clearAllFlushTimers,
  };
}
