/**
 * 情境式快捷欄 API（第三階段第二批模組 G，D-047）
 * POST /api/conversations/{convId}/messages/{messageId}/quick-replies
 * 回覆完成後請模型建議 2 ~ 4 個下一步；已產生過的直接回傳（cached=true），不會再呼叫模型。
 */
import { AttachmentApiError, parseApiErrorResponse } from './attachments';
import type { VisionTarget } from './vision';

export interface QuickReplyItem {
  label: string;
  prompt: string;
}

export interface QuickReplyResult {
  message_id: number;
  items: QuickReplyItem[];
  cached: boolean;
  model?: string | null;
}

export type QuickReplyTarget = VisionTarget;

function sanitizeItems(raw: unknown): QuickReplyItem[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .filter((it): it is QuickReplyItem => !!it && typeof it.label === 'string' && typeof it.prompt === 'string')
    .map((it) => ({ label: it.label, prompt: it.prompt }));
}

export async function requestQuickReplies(
  convId: number,
  messageId: number,
  target: QuickReplyTarget,
  signal?: AbortSignal
): Promise<QuickReplyResult> {
  const res = await fetch(`/api/conversations/${convId}/messages/${messageId}/quick-replies`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      model: target.model,
      api_key_id: target.apiKeyId ?? undefined,
      base_url: target.baseUrl || undefined,
    }),
    signal,
  });
  const text = await res.text();
  let body: any = null;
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
  return {
    message_id: typeof body?.message_id === 'number' ? body.message_id : messageId,
    items: sanitizeItems(body?.items),
    cached: Boolean(body?.cached),
    model: body?.model ?? null,
  };
}
