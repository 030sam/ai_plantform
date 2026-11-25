/**
 * SSE Client (依據 04-api-contract.md §3)
 * 使用 fetch + ReadableStream 實作 POST SSE 串流，並支援 AbortController 斷線取消。
 */

export interface SSECallbacks {
  onMeta?: (data: { user_message_id: number; assistant_message_id: number }) => void;
  onDelta?: (data: { text: string }) => void;
  onUsage?: (data: { input_tokens: number; output_tokens: number; is_estimated: boolean }) => void;
  onWarning?: (data: { code: string; message: string; window?: string }) => void;
  onError?: (data: any) => void;
  onDone?: (data: { status: string }) => void;
}

export async function fetchSSE(
  url: string,
  body: any,
  callbacks: SSECallbacks,
  signal?: AbortSignal
): Promise<void> {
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
    const structuredErr = errorJson?.detail?.error;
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

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split('\n\n');
      buffer = parts.pop() || '';

      for (const part of parts) {
        if (!part.trim()) continue;

        let eventType = 'message';
        let dataStr = '';

        const lines = part.split('\n');
        for (const line of lines) {
          if (line.startsWith('event:')) {
            eventType = line.slice(6).trim();
          } else if (line.startsWith('data:')) {
            dataStr = line.slice(5).trim();
          }
        }

        if (!dataStr) continue;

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
          case 'delta':
            callbacks.onDelta?.(parsedData);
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
            callbacks.onDone?.(parsedData);
            break;
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}
