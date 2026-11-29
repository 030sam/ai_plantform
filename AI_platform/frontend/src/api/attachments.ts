/**
 * 第二階段 PDF 附件、預估確認與快速功能 API Client
 * 嚴格對齊 docs/09-phase2-api-contract.md 與 docs/13-phase2-quick-actions.md
 */

export const LANGUAGE_WHITELIST_DEFAULT = ['繁體中文', 'English', '日本語'] as const;
export const ACTION_TEXT_MAX_LENGTH = 500;

export interface AttachmentAnalysis {
  page_count: number;
  char_count: number;
  avg_chars_per_page: number;
  low_text_pages: number;
  is_scanned_suspected: boolean;
  scan_note: string | null;
}

export interface AttachmentItem {
  id: number;
  conversation_id: number;
  attachment_type: string;
  original_filename: string;
  mime_type: string;
  file_size_bytes: number;
  analysis: AttachmentAnalysis;
  created_at: string;
  deduplicated?: boolean;
}

export interface PdfActionParamDef {
  name: string;
  type: 'enum' | 'text' | string;
  label?: string;
  required: boolean;
  options?: string[];
  default?: string;
  max_length?: number;
  placeholder?: string;
}

export type PdfActionPattern = 'map_reduce' | 'map_only' | 'direct';

export interface PdfActionItem {
  id: string;
  label: string;
  description?: string;
  pattern: PdfActionPattern;
  doc_token_limit?: number | null;
  chunk_overlap_tokens?: number;
  params: PdfActionParamDef[];
  cost_note?: string;
}

export interface PdfActionsResponse {
  actions: PdfActionItem[];
}

export interface EstimateRequest {
  api_key_id: number | null;
  model: string;
  base_url?: string | null;
  action_id?: string;
  params?: Record<string, string>;
  chunk_target_tokens?: number;
  chunk_overlap_tokens?: number;
}

export interface EstimateCalls {
  map: number;
  reduce: number;
  total: number;
}

export interface EstimateTokens {
  document: number;
  input_low: number;
  input_high: number;
  output_low: number;
  output_high: number;
  is_estimated: boolean;
}

export interface EstimateTieredCost {
  applies: boolean;
  threshold_tokens: number;
  tier_calls: number;
  base_usd_low: number;
  base_usd_high: number;
  extra_usd_low: number;
  extra_usd_high: number;
  base_input_price_per_m: number;
  base_output_price_per_m: number;
  tier_input_price_per_m: number;
  tier_output_price_per_m: number;
  source?: string | null;
}

export interface EstimateCost {
  usd_low: number | null;
  usd_high: number | null;
  reason: string | null;
  /** D-034：套用長上下文階梯價時才會出現 */
  tiered?: EstimateTieredCost | null;
}

export interface EstimateRateLimitHint {
  source: string;
  confidence: 'verified' | 'unverified' | 'unknown' | string;
  rpm?: number | null;
  tpm?: number | null;
  rpd?: number | null;
  note?: string | null;
}

export type WarningCode = 'MAP_REDUCE_OVERHEAD' | 'FREE_TIER_DATA_POLICY' | 'NEAR_SOFT_LIMIT' | 'TIERED_PRICING' | string;

export interface EstimateResponse {
  action_id: string;
  strategy: PdfActionPattern;
  chunk_count: number;
  calls: EstimateCalls;
  tokens: EstimateTokens;
  cost: EstimateCost;
  rate_limit_hint?: EstimateRateLimitHint | null;
  requires_confirmation: boolean;
  warnings: WarningCode[];
  estimate_digest: string;
}

export interface StructuredErrorPayload {
  code: string;
  http_status: number | null;
  provider: string | null;
  model: string | null;
  api_key_alias: string | null;
  message: string | null;
  upstream_message: string | null;
  retry_after_seconds: number | null;
  suspected_windows: string[] | null;
  local_estimate: Record<string, number> | null;
  details: Record<string, unknown> | null;
  phase?: string | null;
  index?: number | null;
}

export const ERROR_CODE_MESSAGES: Record<string, string> = {
  ATTACHMENT_TOO_LARGE: '檔案大小超過上傳上限（預設 20 MB），請壓縮或拆分後再試。',
  ATTACHMENT_TYPE_UNSUPPORTED: '檔案格式不支援，僅接受有效的 PDF 文件（請確認副檔名與檔頭一致）。',
  PDF_ENCRYPTED: '此 PDF 設有密碼保護，本系統不支援解密，請先移除密碼後再上傳。',
  PDF_UNREADABLE: '此 PDF 檔案已損毀或無法解析，請確認檔案是否完整。',
  PDF_TOO_MANY_PAGES: '此 PDF 頁數超過系統上限，請拆分頁數後再處理。',
  PDF_SCANNED_SUSPECTED: '偵測為疑似掃描型 PDF（可抽取文字過少），本系統不支援 OCR，無法執行模型分析。',
  ACTION_PARAM_INVALID: '功能參數缺漏或不合法，請確認目標語言白名單與字數上限（500 字內）。',
  ACTION_DOC_TOO_LONG: '此文件長度超過單次直接處理功能的限制，請改用摘要、重點整理等分塊功能。',
  ESTIMATE_NOT_CONFIRMED: '尚未完成或缺少費用預估確認，請先執行預估並按下確認。',
  ESTIMATE_STALE: '預估結果已過期（附件、模型、金鑰、功能或參數已變更），請重新預估。',
  TIERED_PRICE_CONFIRM_REQUIRED: '本次輸入超過長上下文門檻，將改用較高的階梯單價，請確認金額並按下同意後再執行。',
  KEY_UNUSABLE: '所選 API 金鑰不存在、已刪除或目前不可用，請重新選擇有效金鑰。',
  QUOTA_HARD_LIMIT: '已達當月用量或費用硬上限（含本次預估），系統已拒絕送出以避免超額。',
  PRICE_UNKNOWN: '付費金鑰查無此模型單價，請先於「金鑰管理」設定單價，或開啟「允許未知單價模型照常送出」。',
  NOT_FOUND: '找不到指定的附件、功能或對話。',
  VALIDATION_ERROR: '請求參數格式驗證失敗，請檢查輸入內容。',
  RATE_LIMITED: '上游 API 請求頻率已達上限（HTTP 429），請稍後再試。',
  QUOTA_EXHAUSTED: '上游 API 配額已用罄，請檢查帳號額度。',
  AUTH_FAILED: 'API 金鑰驗證失敗，請檢查金鑰是否正確且未過期。',
  MODEL_NOT_FOUND: '找不到指定模型或無權限存取該模型。',
  TIMEOUT: '上游模型回應逾時，請稍後重試。',
  NETWORK_ERROR: '網路連線異常，無法連接伺服器或模型服務。',
  SERVER_ERROR: '伺服器或模型供應商暫時發生內部錯誤，請稍後再試。',
  INTERNAL_ERROR: '系統發生未預期的內部錯誤。',
  UNKNOWN: '發生未預期的錯誤，請檢視詳細資訊。',
};

export const ERROR_CODE_TITLES: Record<string, string> = {
  ATTACHMENT_TOO_LARGE: '檔案超過大小限制',
  ATTACHMENT_TYPE_UNSUPPORTED: '檔案格式不支援',
  PDF_ENCRYPTED: '無法讀取加密檔案',
  PDF_UNREADABLE: 'PDF 檔案損毀或無法解析',
  PDF_TOO_MANY_PAGES: '頁數超過上限',
  PDF_SCANNED_SUSPECTED: '偵測為掃描疑似檔案',
  ACTION_PARAM_INVALID: '功能參數不合法',
  ACTION_DOC_TOO_LONG: '文件長度超過單次處理上限',
  ESTIMATE_NOT_CONFIRMED: '尚未確認執行預估',
  ESTIMATE_STALE: '預估結果已過期',
  KEY_UNUSABLE: 'API 金鑰不可用',
  QUOTA_HARD_LIMIT: '已達月費或用量硬上限',
  PRICE_UNKNOWN: '模型單價未知',
  RATE_LIMITED: '上游請求受限 (HTTP 429)',
  QUOTA_EXHAUSTED: '上游配額已用罄',
  AUTH_FAILED: 'API 金鑰驗證失敗',
  MODEL_NOT_FOUND: '找不到指定模型',
  TIMEOUT: '模型連線逾時',
  NETWORK_ERROR: '網路連線異常',
  SERVER_ERROR: '伺服器或供應商錯誤',
  NOT_FOUND: '找不到目標資源',
  VALIDATION_ERROR: '請求驗證失敗',
  INTERNAL_ERROR: '系統內部錯誤',
  UNKNOWN: '請求失敗',
};

export function getErrorTitle(code?: string | null): string {
  const normalized = (code || '').trim().toUpperCase();
  return (normalized && ERROR_CODE_TITLES[normalized]) || ERROR_CODE_TITLES.UNKNOWN;
}

export const WARNING_CODE_MESSAGES: Record<string, string> = {
  MAP_REDUCE_OVERHEAD: '分塊 Map-Reduce 總輸入 Token 消耗通常約為原文的 1.2～1.6 倍。',
  FREE_TIER_DATA_POLICY: '免費層提示：依供應商（例如 Google Gemini 免費層）條款，輸入內容可能被用於改善產品與服務。',
  NEAR_SOFT_LIMIT: '本機估算已接近設定的軟上限或配額警戒線，請留意呼叫次數與費用消耗。',
  TIERED_PRICING: '本次有呼叫的輸入超過長上下文門檻，該次呼叫的輸入與輸出都會改用較高的階梯單價。',
};

export function getFriendlyErrorMessage(code?: string | null, serverMessage?: string | null): string {
  const normalizedCode = (code || '').trim().toUpperCase();
  const mapped = normalizedCode ? ERROR_CODE_MESSAGES[normalizedCode] : undefined;
  const trimmedServerMsg = typeof serverMessage === 'string' ? serverMessage.trim() : '';

  if (mapped && trimmedServerMsg && trimmedServerMsg !== mapped) {
    return `${mapped}（${trimmedServerMsg}）`;
  }
  if (mapped) return mapped;
  if (trimmedServerMsg) return trimmedServerMsg;
  return ERROR_CODE_MESSAGES.UNKNOWN;
}

export function formatMissingField(value: unknown): string {
  if (value === null || value === undefined) return '未提供';
  if (Array.isArray(value)) {
    return value.length > 0 ? value.join(', ') : '未提供';
  }
  const str = String(value).trim();
  return str.length > 0 ? str : '未提供';
}

export function parseApiErrorResponse(httpStatus: number, body: unknown): StructuredErrorPayload {
  const record = (body && typeof body === 'object' ? body : {}) as Record<string, any>;
  const rawErr =
    (record.error && typeof record.error === 'object' ? record.error : null) ??
    (record.detail?.error && typeof record.detail.error === 'object' ? record.detail.error : null);

  if (rawErr) {
    const code = String(rawErr.code || `HTTP_${httpStatus || 500}`);
    return {
      code,
      http_status: typeof rawErr.http_status === 'number' ? rawErr.http_status : httpStatus || null,
      provider: rawErr.provider ?? null,
      model: rawErr.model ?? null,
      api_key_alias: rawErr.api_key_alias ?? null,
      message: rawErr.message ?? getFriendlyErrorMessage(code),
      upstream_message: rawErr.upstream_message ?? null,
      retry_after_seconds:
        typeof rawErr.retry_after_seconds === 'number' ? rawErr.retry_after_seconds : null,
      suspected_windows: Array.isArray(rawErr.suspected_windows) ? rawErr.suspected_windows : null,
      local_estimate:
        rawErr.local_estimate && typeof rawErr.local_estimate === 'object'
          ? rawErr.local_estimate
          : null,
      details: rawErr.details && typeof rawErr.details === 'object' ? rawErr.details : null,
      phase: rawErr.phase ?? null,
      index: typeof rawErr.index === 'number' ? rawErr.index : null,
    };
  }

  const detailStr =
    typeof record.detail === 'string'
      ? record.detail
      : typeof record.message === 'string'
        ? record.message
        : null;

  const fallbackCode = statusToDefaultCode(httpStatus);
  return {
    code: fallbackCode,
    http_status: httpStatus || null,
    provider: null,
    model: null,
    api_key_alias: null,
    message: detailStr || getFriendlyErrorMessage(fallbackCode),
    upstream_message: null,
    retry_after_seconds: null,
    suspected_windows: null,
    local_estimate: null,
    details: null,
    phase: null,
    index: null,
  };
}

function statusToDefaultCode(status: number): string {
  switch (status) {
    case 403:
      return 'QUOTA_HARD_LIMIT';
    case 404:
      return 'NOT_FOUND';
    case 409:
      return 'KEY_UNUSABLE';
    case 413:
      return 'ATTACHMENT_TOO_LARGE';
    case 415:
      return 'ATTACHMENT_TYPE_UNSUPPORTED';
    case 422:
      return 'VALIDATION_ERROR';
    case 429:
      return 'RATE_LIMITED';
    default:
      return status >= 500 ? 'SERVER_ERROR' : 'UNKNOWN';
  }
}

export class AttachmentApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly friendlyMessage: string;
  readonly payload: StructuredErrorPayload;

  constructor(payload: StructuredErrorPayload, status?: number) {
    const resolvedStatus = status ?? payload.http_status ?? 500;
    const friendly = getFriendlyErrorMessage(payload.code, payload.message);
    super(friendly);
    this.name = 'AttachmentApiError';
    this.status = resolvedStatus;
    this.code = payload.code;
    this.friendlyMessage = friendly;
    this.payload = {
      ...payload,
      http_status: payload.http_status ?? resolvedStatus,
    };
  }
}

function createAbortError(message = '操作已取消'): Error {
  if (typeof DOMException !== 'undefined') {
    return new DOMException(message, 'AbortError');
  }
  const err = new Error(message);
  err.name = 'AbortError';
  return err;
}

export interface UploadAttachmentOptions {
  onProgress?: (percent: number, loaded: number, total: number) => void;
  signal?: AbortSignal;
}

/**
 * 上傳 PDF 附件至指定對話，支援 XHR 上傳進度追蹤與 AbortSignal 取消。
 * HTTP 201 為新建附件，HTTP 200 為同對話 sha256 去重回傳既有附件。
 */
export function uploadAttachment(
  conversationId: number,
  file: File,
  options: UploadAttachmentOptions = {}
): Promise<AttachmentItem> {
  const { onProgress, signal } = options;

  if (signal?.aborted) {
    return Promise.reject(createAbortError('上傳已取消'));
  }

  return new Promise<AttachmentItem>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const formData = new FormData();
    formData.append('file', file);

    let settled = false;
    const cleanup = () => {
      if (signal) {
        signal.removeEventListener('abort', onAbortSignal);
      }
    };

    const onAbortSignal = () => {
      xhr.abort();
    };

    if (signal) {
      signal.addEventListener('abort', onAbortSignal, { once: true });
    }

    xhr.open('POST', `/api/conversations/${conversationId}/attachments`, true);

    if (xhr.upload) {
      xhr.upload.onprogress = (evt: ProgressEvent) => {
        if (evt.lengthComputable && evt.total > 0) {
          const percent = Math.min(100, Math.round((evt.loaded / evt.total) * 100));
          onProgress?.(percent, evt.loaded, evt.total);
        } else {
          onProgress?.(0, evt.loaded, evt.total);
        }
      };
    }

    xhr.onload = () => {
      if (settled) return;
      settled = true;
      cleanup();

      let parsedBody: unknown = null;
      if (xhr.responseText) {
        try {
          parsedBody = JSON.parse(xhr.responseText);
        } catch {
          parsedBody = { detail: xhr.responseText };
        }
      }

      if (xhr.status >= 200 && xhr.status < 300) {
        onProgress?.(100, file.size, file.size);
        const item = parsedBody as AttachmentItem;
        resolve({
          ...item,
          deduplicated: xhr.status === 200,
        });
        return;
      }

      const errPayload = parseApiErrorResponse(xhr.status, parsedBody);
      reject(new AttachmentApiError(errPayload, xhr.status));
    };

    xhr.onerror = () => {
      if (settled) return;
      settled = true;
      cleanup();
      reject(
        new AttachmentApiError(
          {
            code: 'NETWORK_ERROR',
            http_status: xhr.status || null,
            provider: null,
            model: null,
            api_key_alias: null,
            message: ERROR_CODE_MESSAGES.NETWORK_ERROR,
            upstream_message: null,
            retry_after_seconds: null,
            suspected_windows: null,
            local_estimate: null,
            details: null,
          },
          xhr.status || 0
        )
      );
    };

    xhr.onabort = () => {
      if (settled) return;
      settled = true;
      cleanup();
      reject(createAbortError('上傳已取消'));
    };

    xhr.send(formData);
  });
}

async function handleJsonResponse<T>(res: Response): Promise<T> {
  let body: unknown = null;
  const text = await res.text();
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = { detail: text };
    }
  }
  if (!res.ok) {
    const payload = parseApiErrorResponse(res.status, body);
    throw new AttachmentApiError(payload, res.status);
  }
  return body as T;
}

/**
 * 列出指定對話的附件（不含伺服器路徑與抽取全文）。
 */
export async function listAttachments(
  conversationId: number,
  signal?: AbortSignal
): Promise<AttachmentItem[]> {
  const res = await fetch(`/api/conversations/${conversationId}/attachments`, {
    method: 'GET',
    signal,
  });
  const data = await handleJsonResponse<
    AttachmentItem[] | { attachments?: AttachmentItem[]; items?: AttachmentItem[] }
  >(res);
  if (Array.isArray(data)) return data;
  return data.attachments ?? data.items ?? [];
}

/**
 * 刪除指定附件（DB 與本機檔案含 sidecar）。
 */
export async function deleteAttachment(attachmentId: number, signal?: AbortSignal): Promise<void> {
  const res = await fetch(`/api/attachments/${attachmentId}`, {
    method: 'DELETE',
    signal,
  });
  if (res.status === 204 || res.ok) {
    return;
  }
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  const payload = parseApiErrorResponse(res.status, body);
  throw new AttachmentApiError(payload, res.status);
}

/**
 * 計算附件在指定模型、金鑰、功能與參數下的切塊、Token 與費用預估（不呼叫任何模型）。
 */
export async function estimateAttachment(
  attachmentId: number,
  request: EstimateRequest,
  signal?: AbortSignal
): Promise<EstimateResponse> {
  const res = await fetch(`/api/attachments/${attachmentId}/estimate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
    signal,
  });
  return handleJsonResponse<EstimateResponse>(res);
}

/**
 * 取得預設 PDF 快速功能目錄（僅含公開欄位，不含提示詞）。
 */
export async function fetchPdfActions(signal?: AbortSignal): Promise<PdfActionItem[]> {
  const res = await fetch('/api/pdf-actions', {
    method: 'GET',
    signal,
  });
  const data = await handleJsonResponse<PdfActionsResponse | PdfActionItem[]>(res);
  if (Array.isArray(data)) return data;
  return data.actions ?? [];
}
