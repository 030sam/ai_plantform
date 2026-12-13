/**
 * D-073：GET /api/system/status —— 這台電腦缺了什麼（MySQL、Embedding、Tesseract）。
 * 只讀狀態；前端用來在頂端顯示「資料庫無法使用」或「連不到後端」的提示列。
 */

export interface DependencyStatus {
  ready: boolean;
  reason: string | null;
  hint: string | null;
  message?: string | null;
  model?: string | null;
}

export interface SystemStatus {
  database: DependencyStatus;
  embedding: DependencyStatus;
  tesseract: DependencyStatus;
}

/** 檢查結果：ok（拿到狀態）、backend_down（後端沒回應或不是預期的回應） */
export type SystemStatusResult =
  | { kind: 'ok'; status: SystemStatus }
  | { kind: 'backend_down' };

function isDependencyStatus(value: unknown): value is DependencyStatus {
  return Boolean(value) && typeof (value as DependencyStatus).ready === 'boolean';
}

export async function fetchSystemStatus(signal?: AbortSignal): Promise<SystemStatusResult | null> {
  let res: Response;
  try {
    res = await fetch('/api/system/status', { method: 'GET', signal });
  } catch (err: any) {
    if (err?.name === 'AbortError') return null;
    return { kind: 'backend_down' };
  }
  let data: any = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (res.ok && data && isDependencyStatus(data.database)) {
    return { kind: 'ok', status: data as SystemStatus };
  }
  // Vite 轉送不到後端時回 5xx 且沒有 JSON 本文 → 視為後端沒有啟動
  if (!res.ok && (res.status >= 500 || res.status === 0) && !data) {
    return { kind: 'backend_down' };
  }
  // 其他情況（例如舊版後端沒有這個端點）不顯示提示，維持原本畫面
  return null;
}
