/**
 * 模型看圖能力 API（第三階段第二批模組 D，D-046）
 * - GET /api/vision-models/check：目前模型能不能看圖
 * - PUT /api/vision-models：自架模型（LM Studio 等）勾選／取消「支援看圖」
 */
import { AttachmentApiError, parseApiErrorResponse } from './attachments';

export interface VisionSupport {
  model: string;
  supports_vision: boolean;
  /** registry = 模型註冊表；litellm = LiteLLM 內附資料；user = 使用者勾選（自架模型）；unknown = 查不到 */
  source: 'registry' | 'litellm' | 'user' | 'unknown' | string;
  custom_endpoint: boolean;
}

export interface VisionTarget {
  model: string;
  apiKeyId: number | null;
  baseUrl: string;
}

async function parse<T>(res: Response): Promise<T> {
  const text = await res.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = { detail: text };
    }
  }
  if (!res.ok) {
    throw new AttachmentApiError(parseApiErrorResponse(res.status, body), res.status);
  }
  return body as T;
}

export async function checkVisionSupport(target: VisionTarget, signal?: AbortSignal): Promise<VisionSupport> {
  const params = new URLSearchParams({ model: target.model });
  if (target.apiKeyId !== null && target.apiKeyId !== undefined) params.set('api_key_id', String(target.apiKeyId));
  if (target.baseUrl) params.set('base_url', target.baseUrl);
  const res = await fetch(`/api/vision-models/check?${params.toString()}`, { method: 'GET', signal });
  return parse<VisionSupport>(res);
}

export async function setSelfHostedVision(target: VisionTarget, supportsVision: boolean): Promise<VisionSupport> {
  const res = await fetch('/api/vision-models', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      model: target.model,
      api_key_id: target.apiKeyId ?? undefined,
      base_url: target.baseUrl || undefined,
      supports_vision: supportsVision,
    }),
  });
  return parse<VisionSupport>(res);
}
