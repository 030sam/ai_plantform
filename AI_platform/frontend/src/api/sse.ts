/**
 * SSE Client (依據 04-api-contract.md §3 與 09-phase2-api-contract.md §3)
 * 使用 fetch + ReadableStream 實作 POST SSE 串流，並支援 AbortController 斷線取消。
 */

import type { WebSearchMeta } from './webSearch';

export interface SSEMetaData {
  user_message_id: number;
  assistant_message_id: number;
  action_id?: string;
  strategy?: 'direct' | 'map_reduce' | 'map_only' | string;
  chunk_count?: number;
  /** D-050：這則回答有先搜尋網頁時，附上關鍵字與來源（編號、標題、網址） */
  web_search?: WebSearchMeta;
}

export interface SSEProgressData {
  phase: 'map' | 'reduce' | 'direct' | string;
  index: number;
  total: number;
  status?: 'start' | 'done' | string;
  pages?: string;
  message?: string;
}

export interface SSEUsageData {
  input_tokens: number;
  output_tokens: number;
  is_estimated: boolean;
  calls?: number;
}

export interface SSEWarningData {
  code: string;
  message: string;
  window?: string;
}

export interface SSEStructuredError {
  code?: string;
  http_status?: number | null;
  provider?: string | null;
  model?: string | null;
  api_key_alias?: string | null;
  message?: string | null;
  upstream_message?: string | null;
  retry_after_seconds?: number | null;
  suspected_windows?: string[] | null;
  local_estimate?: Record<string, any> | null;
  phase?: string | null;
  index?: number | null;
  details?: Record<string, any> | null;
}

export interface PdfRunRequest {
  attachment_id: number;
  api_key_id: number | null;
  model: string;
  base_url?: string;
  action_id?: string;
  params?: Record<string, any>;
  chunk_target_tokens?: number;
  chunk_overlap_tokens?: number;
  estimate_digest: string;
  scenario?: string;
  /** D-034：使用者已在預估卡同意長上下文階梯價 */
  confirm_tiered_pricing?: boolean;
}

export interface SSECallbacks {
  onMeta?: (data: SSEMetaData) => void;
  onProgress?: (data: SSEProgressData) => void;
  onDelta?: (data: { text: string }) => void;
  /** D-052：模型的思考過程（正式回答開始前） */
  onReasoning?: (data: { text: string }) => void;
  onUsage?: (data: SSEUsageData) => void;
  onWarning?: (data: SSEWarningData) => void;
  onError?: (data: any) => void;
  onDone?: (data: { status: string }) => void;
}

/**
 * 送出請求並逐一分派 SSE 事件。
 * 回傳值（D-055）：串流結束前有沒有收到 `done` 事件。後端每一輪最後一定送 done；
 * 串流正常結束卻沒有 done，代表連線中途斷了或後端出錯，呼叫端要提示使用者回覆可能不完整。
 */
export async function fetchSSE(
  url: string,
  body: any,
  callbacks: SSECallbacks,
  signal?: AbortSignal
): Promise<boolean> {
  const response = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Accept': 'text/event-stream',
    },
    body: JSON.stringify(body),
    signal,
  });

  if (!response.ok) {
    let errorJson: any = null;
    try {
      errorJson = await response.json();
    } catch {
      // ignore
    }
    const structuredErr = errorJson?.detail?.error || errorJson?.error;
    const msg = structuredErr
      ? `[${structuredErr.code || `HTTP_${response.status}`}] ${structuredErr.message || '請求被拒絕'}`
      : (errorJson?.detail || `HTTP ${response.status}`);
    const err = new Error(typeof msg === 'string' ? msg : JSON.stringify(msg)) as Error & {
      status?: number;
      errorCode?: string;
      errorDetail?: any;
    };
    err.status = response.status;
    err.errorCode = structuredErr?.code;
    err.errorDetail = structuredErr;
    throw err;
  }

  const reader = response.body?.getReader();
  if (!reader) {
    throw new Error('伺服器未回傳可讀串流 (ReadableStream unavailable)');
  }

  const decoder = new TextDecoder('utf-8');
  let buffer = '';
  let receivedDone = false;

  const dispatchEventBlock = (block: string) => {
    if (!block.trim()) return;

    let eventType = 'message';
    const dataLines: string[] = [];

    const lines = block.split('\n');
    for (const line of lines) {
      if (line.startsWith('event:')) {
        eventType = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trimStart());
      }
    }

    const dataStr = dataLines.join('\n').trim();
    if (!dataStr) return;

    let parsedData: any;
    try {
      parsedData = JSON.parse(dataStr);
    } catch {
      parsedData = dataStr;
    }

    switch (eventType) {
      case 'meta':
        callbacks.onMeta?.(parsedData);
        break;
      case 'progress':
        callbacks.onProgress?.(parsedData);
        break;
      case 'delta':
        callbacks.onDelta?.(parsedData);
        break;
      case 'reasoning':
        callbacks.onReasoning?.(parsedData);
        break;
      case 'usage':
        callbacks.onUsage?.(parsedData);
        break;
      case 'warning':
        callbacks.onWarning?.(parsedData);
        break;
      case 'error':
        callbacks.onError?.(parsedData);
        break;
      case 'done':
        receivedDone = true;
        callbacks.onDone?.(parsedData);
        break;
    }
  };

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        if (buffer.trim()) {
          dispatchEventBlock(buffer.replace(/\r\n/g, '\n'));
          buffer = '';
        }
        break;
      }

      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
      const parts = buffer.split('\n\n');
      buffer = parts.pop() || '';

      for (const part of parts) {
        dispatchEventBlock(part);
      }
    }
  } finally {
    reader.releaseLock();
  }
  return receivedDone;
}

export async function fetchPdfRunSSE(
  conversationId: number,
  body: PdfRunRequest,
  callbacks: SSECallbacks,
  signal?: AbortSignal
): Promise<boolean> {
  return fetchSSE(
    `/api/conversations/${conversationId}/pdf-run`,
    body,
    callbacks,
    signal
  );
}
