/**
 * D-059：模型「思考」能力查詢
 * - GET /api/thinking-models/check：目前選的模型能不能思考、能不能關
 * 後端只讀已知的能力資訊（LiteLLM 內附資料、模型註冊表、自架伺服器的模型資訊端點），不會發訊息測試。
 * D-072：
 * - GET /api/thinking-models/catalog：內建雲端模型能不能思考（模型選擇清單標示用）
 * - GET／PUT /api/thinking-models/forced：「強制使用思考模式」設定（模式設定頁）
 */

/** 「關」的實際效果：off＝不思考；minimum＝降到最低思考量；default＝模型照預設；locked＝不能關 */
export type ThinkingOffEffect = 'off' | 'minimum' | 'default' | 'locked';

export interface ThinkingSupport {
  model: string;
  supports_thinking: boolean;
  /** false：模型固定會思考，開關鎖定為「開」 */
  can_disable: boolean;
  /** registry | litellm | litellm_params | lmstudio | ollama | llamacpp | name_rule | unknown */
  source: string;
  custom_endpoint: boolean;
  /** D-072：使用者在設定頁勾選了「強制使用思考模式」 */
  forced: boolean;
  off_effect: ThinkingOffEffect;
}

export interface ThinkingCatalogItem {
  model: string;
  supports_thinking: boolean;
  can_disable: boolean;
  forced: boolean;
  off_effect: ThinkingOffEffect;
}

export interface ForcedThinking {
  cloud: string[];
  self_hosted: string[];
}

export type ThinkingScope = 'cloud' | 'self_hosted';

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
    forced: body?.forced === true,
    off_effect: normalizeOffEffect(body?.off_effect),
  };
}

function normalizeOffEffect(value: unknown): ThinkingOffEffect {
  return value === 'minimum' || value === 'default' || value === 'locked' ? value : 'off';
}

async function errorMessage(res: Response, fallback: string): Promise<string> {
  try {
    const body = await res.json();
    const msg = body?.detail?.error?.message;
    if (typeof msg === 'string' && msg) return msg;
  } catch {
    // ignore
  }
  return `${fallback}（HTTP ${res.status}）`;
}

export async function fetchThinkingCatalog(signal?: AbortSignal): Promise<ThinkingCatalogItem[]> {
  const res = await fetch('/api/thinking-models/catalog', { method: 'GET', signal });
  if (!res.ok) throw new Error(await errorMessage(res, '讀取模型思考能力失敗'));
  const body = await res.json();
  const list: unknown[] = Array.isArray(body?.models) ? body.models : [];
  return list
    .filter((m): m is Record<string, unknown> => !!m && typeof m === 'object' && typeof (m as any).model === 'string')
    .map(m => ({
      model: String(m.model),
      supports_thinking: m.supports_thinking === true,
      can_disable: m.can_disable !== false,
      forced: m.forced === true,
      off_effect: normalizeOffEffect(m.off_effect),
    }));
}

function normalizeForced(body: any): ForcedThinking {
  const pick = (v: unknown) => (Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : []);
  return { cloud: pick(body?.cloud), self_hosted: pick(body?.self_hosted) };
}

export async function fetchForcedThinking(): Promise<ForcedThinking> {
  const res = await fetch('/api/thinking-models/forced', { method: 'GET' });
  if (!res.ok) throw new Error(await errorMessage(res, '讀取思考模式設定失敗'));
  return normalizeForced(await res.json());
}

export async function setForcedThinking(model: string, scope: ThinkingScope, force: boolean): Promise<ForcedThinking> {
  const res = await fetch('/api/thinking-models/forced', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model, scope, force }),
  });
  if (!res.ok) throw new Error(await errorMessage(res, '儲存思考模式設定失敗'));
  return normalizeForced(await res.json());
}

/** D-072：模型選擇清單共用的快取（同一頁面只查一次；設定頁改了強制開啟後清掉重查） */
let catalogCache: Promise<Map<string, ThinkingCatalogItem>> | null = null;

export function loadThinkingCatalogCached(): Promise<Map<string, ThinkingCatalogItem>> {
  if (!catalogCache) {
    catalogCache = fetchThinkingCatalog()
      .then(list => new Map(list.map(item => [item.model, item])))
      .catch(err => {
        catalogCache = null;
        throw err;
      });
  }
  return catalogCache;
}

export function clearThinkingCatalogCache(): void {
  catalogCache = null;
}

/** 模型選擇清單上的標示文字 */
export function thinkingBadgeLabel(info: Pick<ThinkingSupport, 'supports_thinking' | 'can_disable' | 'forced'> | null | undefined): string {
  if (!info) return '';
  if (!info.supports_thinking) return '不可思考';
  if (info.forced) return '強制思考';
  if (!info.can_disable) return '固定思考';
  return '可思考';
}
