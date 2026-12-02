/**
 * D-048：換模型再跑／重新生成時，決定要送哪一把金鑰、哪個自架網址（不改右下角目前選的模型與金鑰）。
 * 規則與 ChatView 的 getRequestKeyContext（P-15）、onModelQuickSelect 一致：
 * - 雲端模型：依模型名稱判斷供應商，優先用目前選的金鑰（同供應商），否則用第一把同供應商的金鑰
 * - 自架模型：金鑰自己綁了同一個網址 → 只送金鑰；有未綁網址的自架金鑰 → 金鑰＋網址；都沒有 → 只送網址
 */
export interface RunKeyItem {
  id: number;
  alias: string;
  provider: string;
  billing_mode?: string;
  base_url?: string | null;
}

export interface RunTarget {
  model: string;
  apiKeyId: number | null;
  baseUrl: string;
}

export type RunTargetResult = { ok: true; target: RunTarget } | { ok: false; error: string };

const SELF_HOSTED_PROVIDERS = ['custom', 'openai'];

export function cloudProviderOf(model: string): 'gemini' | 'anthropic' {
  const lower = model.toLowerCase();
  return lower.includes('gemini') || lower.includes('gemma') || lower === 'antigravity' ? 'gemini' : 'anthropic';
}

function normUrl(url: string | null | undefined): string {
  return (url || '').trim().replace(/\/+$/, '');
}

export function resolveRunTarget(
  model: string,
  baseUrl: string,
  keys: RunKeyItem[],
  selectedKeyId: number | null
): RunTargetResult {
  const name = model.trim();
  if (!name) return { ok: false, error: '請選擇模型' };
  const url = baseUrl.trim();
  const selected = keys.find((k) => k.id === selectedKeyId) ?? null;

  if (url) {
    const selfHosted = keys.filter((k) => SELF_HOSTED_PROVIDERS.includes(k.provider.toLowerCase()));
    const bound = selfHosted.find((k) => normUrl(k.base_url) === normUrl(url));
    if (bound) return { ok: true, target: { model: name, apiKeyId: bound.id, baseUrl: '' } };
    const unbound =
      (selected && SELF_HOSTED_PROVIDERS.includes(selected.provider.toLowerCase()) && !normUrl(selected.base_url) ? selected : null) ??
      selfHosted.find((k) => !normUrl(k.base_url)) ??
      null;
    return { ok: true, target: { model: name, apiKeyId: unbound ? unbound.id : null, baseUrl: url } };
  }

  const provider = cloudProviderOf(name);
  const matches = keys.filter((k) => k.provider.toLowerCase() === provider && !normUrl(k.base_url));
  const key = (selected && matches.some((k) => k.id === selected.id) ? selected : null) ?? matches[0] ?? null;
  if (!key) {
    return {
      ok: false,
      error: `沒有 ${provider === 'gemini' ? 'Gemini' : 'Anthropic'} 的 API Key，無法使用「${name}」。請先到金鑰管理新增，或改選其他模型。`,
    };
  }
  return { ok: true, target: { model: name, apiKeyId: key.id, baseUrl: '' } };
}

/**
 * 重新生成：用那份回答自己的模型與金鑰。
 * 金鑰還在 → 用它（自架金鑰沒綁網址時補上目前的自架網址）；沒有金鑰（無金鑰自架）→ 用目前的自架網址。
 */
export function resolveRegenerateTarget(
  answer: { model?: string | null; api_key_id?: number | null },
  keys: RunKeyItem[],
  selectedKeyId: number | null,
  currentBaseUrl: string
): RunTargetResult {
  const model = (answer.model || '').trim();
  if (!model) return { ok: false, error: '這份回答沒有記錄模型，請改用「換模型再跑」' };
  const key = answer.api_key_id != null ? keys.find((k) => k.id === answer.api_key_id) ?? null : null;
  if (key) {
    const selfHosted = SELF_HOSTED_PROVIDERS.includes(key.provider.toLowerCase());
    if (selfHosted && !normUrl(key.base_url)) {
      if (!currentBaseUrl.trim()) return { ok: false, error: '請先在右下角「自架 API」設定自架端點位置' };
      return { ok: true, target: { model, apiKeyId: key.id, baseUrl: currentBaseUrl.trim() } };
    }
    return { ok: true, target: { model, apiKeyId: key.id, baseUrl: '' } };
  }
  if (answer.api_key_id != null) {
    // 原本的金鑰已刪除：雲端模型改用同供應商的其他金鑰；找不到再試目前的自架網址
    const cloud = resolveRunTarget(model, '', keys, selectedKeyId);
    if (cloud.ok || !currentBaseUrl.trim()) return cloud;
  }
  if (!currentBaseUrl.trim()) {
    return { ok: false, error: '這份回答來自自架 API，請先在右下角「自架 API」設定端點位置' };
  }
  return resolveRunTarget(model, currentBaseUrl, keys, selectedKeyId);
}
