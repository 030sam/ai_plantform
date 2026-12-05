/**
 * 圖片生成與圖片庫 API（第三階段模組 E，D-049）
 * - POST /api/conversations/{convId}/images/generate：向自架 OpenAI 相容生圖伺服器要一張圖
 * - GET  /api/images：圖片庫（預設只列生成的圖片）
 * 刪除圖片沿用 DELETE /api/attachments/{id}（api/attachments.ts 的 deleteAttachment）。
 */
import { AttachmentApiError, parseApiErrorResponse } from './attachments';

/** 與後端 IMAGE_GEN_SIZES 預設值相同；後端會再檢查一次 */
export const IMAGE_GEN_SIZES = ['256x256', '512x512', '768x768', '1024x1024'] as const;
export const IMAGE_GEN_DEFAULT_SIZE = '512x512';
export const IMAGE_GEN_MAX_PROMPT_CHARS = 2000;

export interface ImageGenTarget {
  model: string;
  baseUrl: string;
  apiKeyId?: number | null;
  size: string;
}

export interface ImageGenResult {
  user_message_id: number;
  assistant_message_id: number;
  attachment_id: number;
  filename: string;
  mime_type: string;
  width: number;
  height: number;
  size: string;
}

export type GallerySource = 'generated' | 'upload' | 'all';

export interface GalleryItem {
  attachment_id: number;
  conversation_id: number;
  conversation_title?: string | null;
  message_id?: number | null;
  source: string;
  prompt?: string | null;
  filename: string;
  mime_type: string;
  file_size_bytes: number;
  created_at: string;
}

export interface GalleryPage {
  items: GalleryItem[];
  total: number;
}

async function readJson(res: Response): Promise<any> {
  const text = await res.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return { detail: text };
  }
}

export async function generateImage(
  convId: number,
  prompt: string,
  target: ImageGenTarget,
  signal?: AbortSignal
): Promise<ImageGenResult> {
  const res = await fetch(`/api/conversations/${convId}/images/generate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      prompt,
      model: target.model,
      base_url: target.baseUrl || undefined,
      api_key_id: target.apiKeyId ?? undefined,
      size: target.size,
    }),
    signal,
  });
  const body = await readJson(res);
  if (!res.ok) {
    throw new AttachmentApiError(parseApiErrorResponse(res.status, body), res.status);
  }
  return body as ImageGenResult;
}

export async function listGalleryImages(
  params: { source?: GallerySource; conversationId?: number | null; limit?: number; offset?: number } = {},
  signal?: AbortSignal
): Promise<GalleryPage> {
  const qs = new URLSearchParams();
  qs.set('source', params.source ?? 'generated');
  if (params.conversationId != null) qs.set('conversation_id', String(params.conversationId));
  qs.set('limit', String(params.limit ?? 60));
  qs.set('offset', String(params.offset ?? 0));
  const res = await fetch(`/api/images?${qs.toString()}`, { signal });
  const body = await readJson(res);
  if (!res.ok) {
    throw new AttachmentApiError(parseApiErrorResponse(res.status, body), res.status);
  }
  return {
    items: Array.isArray(body?.items) ? (body.items as GalleryItem[]) : [],
    total: typeof body?.total === 'number' ? body.total : 0,
  };
}
