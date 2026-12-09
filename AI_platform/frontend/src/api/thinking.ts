/**
 * D-059：模型「思考」能力查詢
 * - GET /api/thinking-models/check：目前選的模型能不能思考、能不能關
 * 後端只讀已知的能力資訊（LiteLLM 內附資料、模型註冊表、自架伺服器的模型資訊端點），不會發訊息測試。
 */

export interface ThinkingSupport {
  model: string;
  supports_thinking: boolean;
  /** false：模型固定會思考，開關鎖定為「開」 */
  can_disable: boolean;
  /** registry | litellm | litellm_params | lmstudio | ollama | llamacpp | name_rule | unknown */
  source: string;
  custom_endpoint: boolean;
}

export interface ThinkingTarget {
  model: string;
  apiKeyId: number | null;
  baseUrl: string;
}

export async function checkThinkingSupport(target: ThinkingTarget, signal?: AbortSignal): Promise<ThinkingSupport> {
  const params = new URLSearchParams({ model: target.model });
  if (target.apiKeyId !== null && target.apiKeyId !== undefined) params.set('api_key_id', String(target.apiKeyId));
  if (target.baseUrl) params.set('base_url', target.baseUrl);
  const res = await fetch(`/api/thinking-models/check?${params.toString()}`, { method: 'GET', signal });
  if (!res.ok) throw new Error(`thinking check failed: ${res.status}`);
  const body = (await res.json()) as Partial<ThinkingSupport> | null;
  return {
    model: String(body?.model ?? target.model),
    supports_thinking: body?.supports_thinking === true,
    can_disable: body?.can_disable !== false,
    source: String(body?.source ?? 'unknown'),
    custom_endpoint: body?.custom_endpoint === true,
  };
}
