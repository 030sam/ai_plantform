<script setup lang="ts">
import { ref, computed, onMounted } from 'vue';

interface APIKeyItem {
  id: number;
  alias: string;
  provider: string;
  key_last4: string;
  base_url?: string | null;
  billing_mode: string;
  allow_unknown_price?: boolean;
  limits?: {
    soft_tokens?: number | null;
    hard_tokens?: number | null;
    soft_usd?: number | null;
    hard_usd?: number | null;
  };
  is_deleted: boolean;
  data_policy_notice?: string;
  created_at: string;
}

interface PricingItem {
  id: number;
  provider: string;
  model: string;
  input_price_per_m: number;
  output_price_per_m: number;
  source_note?: string | null;
  tier_threshold_tokens?: number | null;
  input_price_per_m_above?: number | null;
  output_price_per_m_above?: number | null;
  updated_at: string;
}

const keys = ref<APIKeyItem[]>([]);
const pricingList = ref<PricingItem[]>([]);
const loading = ref(true);
const showAddModal = ref(false);
const testResult = ref<{ id: number; message: string; ok: boolean } | null>(null);

// 表單輸入
const newAlias = ref('');
const newProvider = ref('gemini');
const newKey = ref('');
const newBaseUrl = ref('');
const newBillingMode = ref('free');
// <input type="number"> 的 v-model 會回傳 number（清空時為空字串），型別需同時容納兩者
type NumericInput = string | number | null | undefined;
const newSoftLimitTokens = ref<NumericInput>('');
const newHardLimitTokens = ref<NumericInput>('');
const newSoftLimitUsd = ref<NumericInput>('');
const newHardLimitUsd = ref<NumericInput>('');
const newAllowUnknownPrice = ref(false);
const formError = ref('');

// 單價設定輸入 (P1-26)
const priceProvider = ref('anthropic');
const priceModel = ref('');
const priceInputPerM = ref<NumericInput>('');
const priceOutputPerM = ref<NumericInput>('');
const priceSourceNote = ref('');
// D-034：長上下文階梯價（選填，三欄需同時填寫）
const priceTierThreshold = ref<NumericInput>('');
const priceTierInputPerM = ref<NumericInput>('');
const priceTierOutputPerM = ref<NumericInput>('');

/** 將 string / number / null / undefined 統一轉為去空白字串（number 輸入框不可直接呼叫 .trim()） */
function toTrimmedString(val: unknown): string {
  if (val === null || val === undefined) return '';
  return String(val).trim();
}

/** 空值回傳 null；非數字回傳 NaN（交由呼叫端判斷為格式錯誤） */
function optionalNumber(val: unknown): number | null {
  const str = toTrimmedString(val);
  if (!str) return null;
  const n = Number(str);
  return Number.isFinite(n) ? n : NaN;
}
const priceFormError = ref('');

const isNonLocalNewBaseUrl = computed(() => {
  const raw = newBaseUrl.value.trim();
  if (!raw) return false;
  try {
    const parsed = new URL(raw);
    const host = parsed.hostname.toLowerCase();
    return host !== 'localhost' && host !== '127.0.0.1' && host !== '::1' && host !== '[::1]';
  } catch {
    return false;
  }
});

// 軟刪除確認
const deletingKey = ref<APIKeyItem | null>(null);

// 模式標示：與頂部導航列相同的「LIVE 正式模式 / 離線模式」，資料同樣來自 /api/health
interface HealthInfo {
  llm_mode: string;
  litellm?: {
    offline_mode: boolean;
    local_cost_map: boolean;
    litellm_version?: string | null;
    message: string;
  };
}
const health = ref<HealthInfo | null>(null);
const priceTableOffline = computed(() =>
  Boolean(health.value?.litellm && (health.value.litellm.offline_mode || health.value.litellm.local_cost_map)),
);

async function loadHealth() {
  try {
    const res = await fetch('/api/health');
    if (res.ok) {
      health.value = await res.json();
    }
  } catch (err) {
    // 取不到就不顯示標示，不影響金鑰與單價功能
    console.error('讀取模式狀態失敗:', err);
  }
}

async function loadKeys() {
  loading.value = true;
  try {
    const [resKeys, resPricing] = await Promise.all([
      fetch('/api/keys'),
      fetch('/api/pricing'),
    ]);
    if (resKeys.ok) {
      keys.value = await resKeys.json();
    }
    if (resPricing.ok) {
      pricingList.value = await resPricing.json();
    }
  } catch (err) {
    console.error('載入金鑰或單價表失敗:', err);
  } finally {
    loading.value = false;
  }
}

function parseOptionalInt(raw: unknown): number | null {
  const trimmed = toTrimmedString(raw);
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) && parsed >= 0 ? Math.floor(parsed) : null;
}

function parseOptionalFloat(raw: unknown): number | null {
  const trimmed = toTrimmedString(raw);
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : null;
}

async function addKey() {
  formError.value = '';
  if (!newAlias.value.trim() || !newKey.value.trim()) {
    formError.value = '請填寫金鑰別名與 API Key';
    return;
  }

  try {
    // D-050：Tavily 金鑰只用於網頁搜尋：不綁網址、一律免費、不設上限
    const isSearchOnly = newProvider.value === 'tavily';
    const isPaid = !isSearchOnly && newBillingMode.value === 'paid';
    const res = await fetch('/api/keys', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        alias: newAlias.value.trim(),
        provider: newProvider.value,
        api_key: newKey.value.trim(),
        base_url: isSearchOnly ? null : newBaseUrl.value.trim() || null,
        billing_mode: isSearchOnly ? 'free' : newBillingMode.value,
        soft_limit_tokens: isPaid ? parseOptionalInt(newSoftLimitTokens.value) : null,
        hard_limit_tokens: isPaid ? parseOptionalInt(newHardLimitTokens.value) : null,
        soft_limit_usd: isPaid ? parseOptionalFloat(newSoftLimitUsd.value) : null,
        hard_limit_usd: isPaid ? parseOptionalFloat(newHardLimitUsd.value) : null,
        allow_unknown_price: isPaid ? newAllowUnknownPrice.value : false,
      }),
    });

    if (res.ok) {
      showAddModal.value = false;
      newAlias.value = '';
      newKey.value = ''; // 依規範即刻清除記憶體明文
      newBaseUrl.value = '';
      newSoftLimitTokens.value = '';
      newHardLimitTokens.value = '';
      newSoftLimitUsd.value = '';
      newHardLimitUsd.value = '';
      newAllowUnknownPrice.value = false;
      await loadKeys();
    } else {
      let msg = '新增失敗';
      try {
        const err = await res.json();
        msg = err.detail || msg;
      } catch {
        const text = await res.text();
        msg = text || `伺服器回應錯誤 (${res.status})`;
      }
      formError.value = msg;
    }
  } catch (err: any) {
    formError.value = err.message || '連線錯誤';
  }
}

async function toggleAllowUnknownPrice(key: APIKeyItem) {
  try {
    const res = await fetch(`/api/keys/${key.id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ allow_unknown_price: !key.allow_unknown_price }),
    });
    if (res.ok) {
      await loadKeys();
    }
  } catch (err) {
    console.error('更新允許未知單價設定失敗:', err);
  }
}

async function savePricing() {
  priceFormError.value = '';
  const modelId = priceModel.value.trim();
  const inPrice = optionalNumber(priceInputPerM.value);
  const outPrice = optionalNumber(priceOutputPerM.value);
  if (
    !modelId ||
    inPrice === null || !Number.isFinite(inPrice) || inPrice < 0 ||
    outPrice === null || !Number.isFinite(outPrice) || outPrice < 0
  ) {
    priceFormError.value = '請填入有效的模型 ID 與非負輸入／輸出單價（USD / 1M Tokens）';
    return;
  }
  const tierThreshold = optionalNumber(priceTierThreshold.value);
  const tierIn = optionalNumber(priceTierInputPerM.value);
  const tierOut = optionalNumber(priceTierOutputPerM.value);
  const tierFilled = [tierThreshold, tierIn, tierOut].filter(v => v !== null).length;
  if (tierFilled > 0) {
    const valid =
      tierFilled === 3 &&
      Number.isInteger(tierThreshold) && (tierThreshold as number) > 0 &&
      Number.isFinite(tierIn) && (tierIn as number) >= 0 &&
      Number.isFinite(tierOut) && (tierOut as number) >= 0;
    if (!valid) {
      priceFormError.value = '階梯價需同時填寫門檻 Token 數（正整數）與超過門檻後的輸入／輸出單價，或全部留空';
      return;
    }
  }
  try {
    const res = await fetch(`/api/pricing/${encodeURIComponent(modelId)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        provider: priceProvider.value,
        input_price_per_m: inPrice,
        output_price_per_m: outPrice,
        source_note: priceSourceNote.value.trim() || null,
        tier_threshold_tokens: tierFilled === 3 ? tierThreshold : null,
        input_price_per_m_above: tierFilled === 3 ? tierIn : null,
        output_price_per_m_above: tierFilled === 3 ? tierOut : null,
      }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      priceFormError.value = typeof err?.detail === 'string' ? err.detail : '儲存模型單價失敗（請檢查欄位格式）';
      return;
    }
    priceModel.value = '';
    priceInputPerM.value = '';
    priceOutputPerM.value = '';
    priceSourceNote.value = '';
    priceTierThreshold.value = '';
    priceTierInputPerM.value = '';
    priceTierOutputPerM.value = '';
    await loadKeys();
  } catch (err: any) {
    priceFormError.value = err?.message || '儲存單價連線錯誤';
  }
}

async function removePricing(id: number) {
  try {
    const res = await fetch(`/api/pricing/${id}`, { method: 'DELETE' });
    if (res.ok) {
      await loadKeys();
    }
  } catch (err) {
    console.error('刪除模型單價失敗:', err);
  }
}

function promptDelete(key: APIKeyItem) {
  deletingKey.value = key;
}

async function confirmDelete() {
  if (!deletingKey.value) return;
  try {
    const res = await fetch(`/api/keys/${deletingKey.value.id}`, {
      method: 'DELETE',
    });
    if (res.ok) {
      deletingKey.value = null;
      await loadKeys();
    }
  } catch (err) {
    console.error('刪除金鑰失敗:', err);
  }
}

async function testConnection(id: number) {
  testResult.value = null;
  try {
    const res = await fetch(`/api/keys/${id}/test`, { method: 'POST' });
    let data: any = {};
    try {
      data = await res.json();
    } catch {
      data = { status: 'error', message: `伺服器回應錯誤 (${res.status})` };
    }
    testResult.value = {
      id,
      message: data.message || '測試失敗',
      ok: data.status === 'ok',
    };
  } catch (err: any) {
    testResult.value = {
      id,
      message: err.message || '測試失敗',
      ok: false,
    };
  }
}

onMounted(() => {
  loadKeys();
  loadHealth();
});
</script>

<template>
  <div class="keys-page">
    <header class="page-header">
      <div>
        <h2>API Key 安全管理</h2>
        <p class="subtitle">
          金鑰以 Fernet 加密儲存，前端絕不儲存明文，全功能支援軟刪除與連線測試
        </p>
      </div>
      <button class="add-btn" @click="showAddModal = true">
        ＋ 新增金鑰
      </button>
    </header>

    <div v-if="loading" class="state-msg">載入中...</div>
    <div v-else-if="keys.length === 0" class="empty-box">
      目前尚未建立任何金鑰，請點擊右上角新增。
    </div>

    <div v-else class="keys-list">
      <div v-for="k in keys" :key="k.id" class="key-card">
        <div class="key-main">
          <div class="key-title-row">
            <span class="key-name">{{ k.alias }}</span>
            <span class="provider-pill">{{ k.provider }}</span>
            <span v-if="k.billing_mode === 'free'" class="tier-pill free">免費額度</span>
            <span v-else class="tier-pill paid">付費 Key</span>
          </div>

          <div class="key-meta">
            <span>末 4 碼：<code>...{{ k.key_last4 }}</code></span>
            <span v-if="k.base_url">自架位置：<code>{{ k.base_url }}</code></span>
            <span v-if="k.billing_mode === 'paid' && k.limits?.hard_usd !== null && k.limits?.hard_usd !== undefined">
              月硬上限：<code>${{ k.limits.hard_usd }}</code>
            </span>
            <span v-if="k.billing_mode === 'paid' && k.limits?.hard_tokens !== null && k.limits?.hard_tokens !== undefined">
              Token 硬上限：<code>{{ k.limits.hard_tokens.toLocaleString() }}</code>
            </span>
            <span>建立時間：{{ new Date(k.created_at).toLocaleDateString() }}</span>
          </div>

          <div v-if="k.billing_mode === 'paid'" class="paid-key-options">
            <label class="inline-check-label">
              <input
                type="checkbox"
                :checked="Boolean(k.allow_unknown_price)"
                @change="toggleAllowUnknownPrice(k)"
              />
              <span>允許未知單價模型照常送出（關閉時遇無單價將防呆阻擋）</span>
            </label>
          </div>

          <!-- Q22 免費層條款提示 (僅限 Google / Gemini 之免費層適用) -->
          <div v-if="k.provider?.toLowerCase() === 'tavily'" class="policy-notice" data-testid="tavily-key-notice">
            🔎 只用於網頁搜尋（對話輸入列的「搜尋」），不會出現在模型的金鑰選單。
          </div>

          <div v-if="k.provider?.toLowerCase() === 'gemini' && k.billing_mode === 'free'" class="policy-notice">
            💡 免費層提示：內容依 Google 條款可能被用於改進服務。
          </div>

          <div v-if="testResult && testResult.id === k.id" :class="['test-alert', { ok: testResult.ok }]">
            {{ testResult.message }}
          </div>
        </div>

        <div class="key-actions">
          <button class="test-btn" @click="testConnection(k.id)">測試連線</button>
          <button class="delete-btn" @click="promptDelete(k)">軟刪除</button>
        </div>
      </div>
    </div>

    <!-- 新增 Modal -->
    <div v-if="showAddModal" class="modal-backdrop">
      <div class="modal">
        <h3>{{ newProvider === 'tavily' ? '新增 Tavily 搜尋金鑰' : '新增 API 金鑰' }}</h3>
        <p class="modal-sub">
          金鑰在後端即刻以 Fernet 加密，密文儲存於 MySQL。<template v-if="newProvider === 'tavily'">這把金鑰只用來搜尋網頁，不選模型；回答用的模型照樣在對話右下角選。</template>
        </p>

        <div v-if="formError" class="form-error">{{ formError }}</div>

        <div class="form-group">
          <label>{{ newProvider === 'tavily' ? '金鑰別名（例如：Tavily 免費）：' : '金鑰別名 (例如: Gemini 個人)：' }}</label>
          <input v-model="newAlias" type="text" :placeholder="newProvider === 'tavily' ? 'Tavily 免費' : '別名'" />
        </div>

        <div class="form-group">
          <label>供應商：</label>
          <select v-model="newProvider">
            <option value="gemini">Google Gemini</option>
            <option value="anthropic">Anthropic Claude</option>
            <option value="custom">自架 / OpenAI 相容 API</option>
            <option value="tavily">Tavily 網頁搜尋（只用於搜尋）</option>
          </select>
          <small v-if="newProvider === 'tavily'" class="tavily-note" data-testid="tavily-note">
            在 tavily.com 註冊後取得（tvly- 開頭）。免費方案每月約 1,000 次搜尋、不需信用卡；用完後搜尋會失敗，沒開隨用隨付（Pay-as-you-go）就不會扣款（以 Tavily 網站為準）。
            開啟「搜尋」時，這則訊息的文字會送到 Tavily；這把金鑰不能用來對話。
          </small>
        </div>

        <div v-if="newProvider !== 'tavily'" class="form-group">
          <label>自架 API 位置 (Base URL，選填)：</label>
          <input
            v-model="newBaseUrl"
            type="url"
            placeholder="例如：http://127.0.0.1:11434/v1（使用官方雲端請留空）"
          />
          <small v-if="isNonLocalNewBaseUrl" style="color: var(--t-warn-fg); display: block; margin-top: 4px;">
            ⚠️ 注意：此為非本機外部位址，對話與金鑰憑證將送往該遠端伺服器。
          </small>
        </div>

        <div v-if="newProvider !== 'tavily'" class="form-group">
          <label>費用模式：</label>
          <select v-model="newBillingMode">
            <option value="free">免費額度 (Free Tier - 以 Rate Limit 管控)</option>
            <option value="paid">付費帳號 (Paid Tier - 適用金額上限)</option>
          </select>
          <small v-if="newProvider === 'gemini' && newBillingMode === 'free'" style="color: var(--t-warn-fg); display: block; margin-top: 4px;">
            💡 依 Google 官方條款，Gemini 免費層內容可能被用於改善 Google 產品與服務。
          </small>
        </div>

        <div v-if="newBillingMode === 'paid' && newProvider !== 'tavily'" class="paid-limits-grid">
          <div class="form-group">
            <label>月軟上限 Token（選填）：</label>
            <input v-model="newSoftLimitTokens" type="number" min="0" placeholder="留空不設限" />
          </div>
          <div class="form-group">
            <label>月硬上限 Token（選填）：</label>
            <input v-model="newHardLimitTokens" type="number" min="0" placeholder="留空不設限" />
          </div>
          <div class="form-group">
            <label>月軟上限 USD（選填）：</label>
            <input v-model="newSoftLimitUsd" type="number" min="0" step="0.01" placeholder="例如 3" />
          </div>
          <div class="form-group">
            <label>月硬上限 USD（選填）：</label>
            <input v-model="newHardLimitUsd" type="number" min="0" step="0.01" placeholder="例如 5" />
          </div>
          <label class="inline-check-label full-span">
            <input v-model="newAllowUnknownPrice" type="checkbox" />
            <span>允許未知單價模型照常送出（預設關閉，無單價時以 HTTP 403 PRICE_UNKNOWN 攔截）</span>
          </label>
        </div>

        <div class="form-group">
          <label>API Key 明文 (送出後即刻自前端抹除)：</label>
          <input v-model="newKey" type="password" :placeholder="newProvider === 'tavily' ? 'tvly-...' : 'AIzaSy... 或 sk-ant-...'" />
        </div>

        <div class="modal-actions">
          <button class="cancel-btn" @click="showAddModal = false">取消</button>
          <button class="confirm-btn" @click="addKey">儲存並加密</button>
        </div>
      </div>
    </div>

    <!-- 刪除確認 Modal -->
    <div v-if="deletingKey" class="modal-backdrop">
      <div class="modal alert-modal">
        <h3>確認軟刪除金鑰？</h3>
        <p class="warning-text">
          ⚠️ <strong>注意：此動作不可復原！</strong><br />
          刪除後密文將在資料庫中<strong>立即清空 (NULL)</strong>。歷史對話與用量將保留「{{ deletingKey.alias }} (已刪除)」標籤，但無法再用於發送新訊息。
        </p>

        <div class="modal-actions">
          <button class="cancel-btn" @click="deletingKey = null">取消</button>
          <button class="danger-btn" @click="confirmDelete">確認刪除 (清空密文)</button>
        </div>
      </div>
    </div>

    <!-- 模型單價設定區 (P1-26：使用者自行依官方定價頁輸入) -->
    <section class="pricing-section">
      <div class="pricing-header">
        <div>
          <div class="pricing-title-row">
            <h3>模型單價管理 (USD / 1M Tokens)</h3>
            <span
              v-if="health && health.llm_mode"
              :class="['pricing-mode-badge', health.llm_mode]"
              data-testid="pricing-llm-mode-badge"
            >
              <span class="status-dot"></span>
              {{ health.llm_mode === 'mock' ? 'MOCK 本機模擬' : 'LIVE 正式模式' }}
            </span>
            <span
              v-if="health && health.litellm"
              :class="['pricing-offline-badge', { online: !priceTableOffline }]"
              data-testid="pricing-offline-badge"
              :title="`${health.litellm.message}（LiteLLM ${health.litellm.litellm_version || '版本未知'}）。價格與 context 資料只會隨套件升級更新。`"
            >
              {{ priceTableOffline ? '離線模式：不連外更新價格表' : '注意：價格表可能連外更新' }}
            </span>
          </div>
          <p class="subtitle">
            依官方定價頁由使用者手動維護；付費 Key 設有 USD 上限但模型查無單價時將啟動防呆阻擋。
          </p>
        </div>
      </div>

      <div v-if="priceFormError" class="form-error">{{ priceFormError }}</div>

      <div class="pricing-form-row">
        <select v-model="priceProvider">
          <option value="anthropic">anthropic</option>
          <option value="gemini">gemini</option>
          <option value="openai">openai / custom</option>
        </select>
        <input v-model="priceModel" type="text" placeholder="模型 ID（例如 claude-sonnet-5-5）" />
        <input v-model="priceInputPerM" type="number" min="0" step="0.001" placeholder="輸入 $/1M" />
        <input v-model="priceOutputPerM" type="number" min="0" step="0.001" placeholder="輸出 $/1M" />
        <input v-model="priceSourceNote" type="text" placeholder="來源備註（選填）" />
        <button type="button" class="confirm-btn" @click="savePricing">儲存單價</button>
      </div>
      <!-- D-034：長上下文階梯價（選填）。例如官方標示「超過 200k tokens 改用較高單價」時填入 -->
      <div class="pricing-form-row tier-row">
        <span class="tier-label">階梯價（選填）：單次輸入超過</span>
        <input
          v-model="priceTierThreshold"
          type="number"
          min="1"
          step="1"
          placeholder="門檻 Tokens（如 200000）"
          data-testid="tier-threshold-input"
        />
        <input v-model="priceTierInputPerM" type="number" min="0" step="0.001" placeholder="超過後輸入 $/1M" />
        <input v-model="priceTierOutputPerM" type="number" min="0" step="0.001" placeholder="超過後輸出 $/1M" />
      </div>
      <p class="subtitle tier-hint">
        超過門檻的那一次請求，輸入與輸出會全部改用階梯單價；送出前系統會顯示金額差額並要求你按「同意」。
        自填單價不會混用 LiteLLM 內建的階梯價，官方有階梯價時請一併填入。
      </p>

      <div v-if="pricingList.length === 0" class="empty-pricing">
        尚未設定自訂模型單價（查無單價的付費請求費用將記為 NULL / 價格未知）。
      </div>
      <div v-else class="pricing-table">
        <div v-for="p in pricingList" :key="p.id" class="pricing-row">
          <span class="provider-pill">{{ p.provider }}</span>
          <code class="pricing-model">{{ p.model }}</code>
          <span>In: ${{ p.input_price_per_m }}/1M</span>
          <span>Out: ${{ p.output_price_per_m }}/1M</span>
          <span v-if="p.tier_threshold_tokens" class="pricing-tier">
            &gt;{{ p.tier_threshold_tokens.toLocaleString() }}：In ${{ p.input_price_per_m_above }} / Out ${{ p.output_price_per_m_above }}
          </span>
          <span class="pricing-note">{{ p.source_note || '未填來源' }}</span>
          <button type="button" class="delete-btn" @click="removePricing(p.id)">刪除</button>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.keys-page {
  padding: 32px 40px;
  max-width: 960px;
  margin: 0 auto;
}

.page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 28px;
}

.page-header h2 {
  font-size: 1.5rem;
  font-weight: 700;
  letter-spacing: -0.01em;
  color: var(--t-text);
}

.subtitle {
  color: var(--color-text-muted);
  font-size: 0.88rem;
  margin-top: 4px;
}

.add-btn {
  padding: 10px 18px;
  background: var(--color-primary-gradient);
  color: var(--t-on-primary);
  border: 1px solid rgba(255, 255, 255, 0.15);
  border-radius: var(--radius-md);
  cursor: pointer;
  font-weight: 600;
  font-size: 0.88rem;
  display: flex;
  align-items: center;
  gap: 6px;
  box-shadow: 0 4px 14px var(--t-primary-shadow);
  transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1);
}

.add-btn:hover {
  transform: translateY(-1px);
  box-shadow: 0 6px 18px var(--t-primary-shadow);
}

.keys-list {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.key-card {
  background: var(--t-panel);
  border: 1px solid var(--t-border);
  border-radius: 18px;
  padding: 18px 22px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  box-shadow: var(--t-shadow-card);
  transition: all 0.2s ease;
}

.key-card:hover {
  border-color: var(--t-border-accent);
  transform: translateY(-2px);
  box-shadow: var(--t-shadow-card-hover);
}

.key-title-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 8px;
}

.key-name {
  font-weight: 700;
  font-size: 1.05rem;
  color: var(--t-text);
}

.provider-pill {
  background: var(--t-input-bg);
  border: 1px solid var(--t-border);
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 0.72rem;
  text-transform: uppercase;
  color: var(--t-text-muted);
  font-weight: 600;
}

.tier-pill.free {
  background: var(--t-ok-bg);
  color: var(--t-ok-fg);
  border: 1px solid var(--t-ok-border);
  font-size: 0.72rem;
  padding: 2px 8px;
  border-radius: 6px;
  font-weight: 600;
}

.tier-pill.paid {
  background: var(--t-primary-soft);
  color: var(--t-primary-text);
  border: 1px solid var(--t-border-accent);
  font-size: 0.72rem;
  padding: 2px 8px;
  border-radius: 6px;
  font-weight: 600;
}

.key-meta {
  font-size: 0.82rem;
  color: var(--color-text-muted);
  display: flex;
  gap: 18px;
}

.key-meta code {
  font-family: var(--font-mono);
  background: var(--t-pop-bg);
  border: 1px solid var(--t-border);
  padding: 2px 6px;
  border-radius: 4px;
  color: var(--t-code-accent);
}

.policy-notice {
  margin-top: 10px;
  font-size: 0.78rem;
  color: var(--t-warn-fg);
  background: var(--t-warn-bg);
  border: 1px solid var(--t-warn-border);
  padding: 6px 12px;
  border-radius: 8px;
  display: inline-block;
}

.test-alert {
  margin-top: 10px;
  font-size: 0.82rem;
  padding: 6px 12px;
  border-radius: 8px;
  background: var(--t-err-bg);
  color: var(--t-err-fg);
  border: 1px solid var(--t-err-border);
}

.test-alert.ok {
  background: var(--t-ok-bg);
  color: var(--t-ok-fg);
  border-color: var(--t-ok-border);
}

.key-actions {
  display: flex;
  gap: 10px;
}

.test-btn, .delete-btn {
  padding: 8px 14px;
  border-radius: var(--radius-sm);
  font-size: 0.84rem;
  cursor: pointer;
  font-weight: 500;
  transition: all 0.2s ease;
}

.test-btn {
  background: var(--t-surface-2);
  border: 1px solid var(--t-border);
  color: var(--t-text);
}

.test-btn:hover {
  background: var(--t-hover-fill);
  border-color: var(--t-border-strong);
}

.delete-btn {
  background: var(--t-err-bg);
  border: 1px solid var(--t-err-border);
  color: var(--t-err-fg);
}

.delete-btn:hover {
  background: var(--t-err-bg);
  border-color: var(--t-err-border);
}

.modal-backdrop {
  position: fixed;
  inset: 0;
  background: var(--t-overlay);
  backdrop-filter: blur(8px);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 100;
}

.modal {
  background: var(--t-pop-bg);
  border: 1px solid var(--t-border-strong);
  border-radius: 20px;
  padding: 28px;
  max-width: 500px;
  width: 90%;
  box-shadow: var(--t-shadow-pop);
  color: var(--t-text);
}

.modal h3 {
  font-size: 1.2rem;
  font-weight: 700;
  margin-bottom: 4px;
}

.modal-sub {
  font-size: 0.82rem;
  color: var(--color-text-muted);
  margin-bottom: 20px;
}

.form-group {
  margin-bottom: 16px;
}

.form-group label {
  display: block;
  font-size: 0.82rem;
  margin-bottom: 6px;
  font-weight: 600;
  color: var(--t-text-soft);
}

.form-group input, .form-group select {
  width: 100%;
  padding: 10px 14px;
  border: 1px solid var(--t-border);
  border-radius: var(--radius-sm);
  background: var(--t-input-bg);
  color: var(--t-text);
  font-family: inherit;
  font-size: 0.88rem;
  outline: none;
  transition: border-color 0.2s;
}

.form-group input:focus, .form-group select:focus {
  border-color: var(--color-primary);
  box-shadow: 0 0 0 3px var(--t-ring);
}

.form-error {
  background: var(--t-err-bg);
  color: var(--t-err-fg);
  border: 1px solid var(--t-err-border);
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  font-size: 0.82rem;
  margin-bottom: 16px;
}

.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
  margin-top: 24px;
}

.cancel-btn, .confirm-btn, .danger-btn {
  padding: 9px 18px;
  border-radius: var(--radius-sm);
  border: none;
  cursor: pointer;
  font-weight: 600;
  font-size: 0.88rem;
  transition: all 0.2s;
}

.cancel-btn {
  background: var(--t-hover-fill);
  color: var(--t-text-soft);
}

.cancel-btn:hover {
  background: var(--t-hover-fill);
}

.confirm-btn {
  background: var(--color-primary-gradient);
  color: var(--t-on-primary);
  box-shadow: 0 4px 12px var(--t-primary-shadow);
}

.confirm-btn:hover {
  box-shadow: 0 6px 16px var(--t-primary-shadow);
}

.danger-btn {
  background: linear-gradient(135deg, #ef4444, #dc2626);
  color: var(--t-on-danger);
  box-shadow: 0 4px 12px rgba(239, 68, 68, 0.35);
}

.warning-text {
  font-size: 0.88rem;
  line-height: 1.6;
  color: var(--t-warn-fg);
  background: var(--t-warn-bg);
  border: 1px solid var(--t-warn-border);
  padding: 14px;
  border-radius: var(--radius-md);
  margin-bottom: 14px;
}

.paid-key-options {
  margin-top: 8px;
}

.inline-check-label {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 0.8rem;
  color: var(--t-text-soft);
  cursor: pointer;
}

.paid-limits-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 10px;
  margin-bottom: 10px;
}

.paid-limits-grid .full-span {
  grid-column: span 2;
}

.pricing-section {
  margin-top: 32px;
  padding-top: 24px;
  border-top: 1px solid var(--t-border);
}

.pricing-header h3 {
  font-size: 1.12rem;
  font-weight: 700;
  color: var(--t-text);
  margin-bottom: 4px;
}

/* 單價標題旁的模式標示（樣式與頂部導航列一致） */
.pricing-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 4px;
}

.pricing-title-row h3 {
  margin-bottom: 0;
}

.pricing-mode-badge,
.pricing-offline-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px;
  border-radius: 9999px;
  font-size: 0.72rem;
  font-weight: 600;
  letter-spacing: 0.02em;
  border: 1px solid var(--t-ok-border);
  background: var(--t-ok-bg);
  color: var(--t-ok-fg);
}

.pricing-offline-badge {
  cursor: help;
}

.pricing-mode-badge.mock,
.pricing-offline-badge.online {
  background: var(--t-warn-bg);
  color: var(--t-warn-fg);
  border-color: var(--t-warn-border);
}

.pricing-mode-badge .status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--t-ok-dot);
  box-shadow: 0 0 8px var(--t-ok-dot);
}

.pricing-mode-badge.mock .status-dot {
  background: var(--t-warn-dot);
  box-shadow: 0 0 8px var(--t-warn-dot);
}

.pricing-form-row {
  display: grid;
  grid-template-columns: 120px 1.4fr 110px 110px 1.2fr auto;
  gap: 8px;
  margin: 14px 0;
}

.pricing-form-row input,
.pricing-form-row select {
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--t-border-strong);
  background: var(--t-input-bg);
  color: var(--t-text);
  font-size: 0.82rem;
}

.empty-pricing {
  font-size: 0.84rem;
  color: var(--color-text-muted);
  padding: 12px 0;
}

.pricing-table {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.pricing-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 14px;
  border-radius: var(--radius-sm);
  background: var(--t-surface-2);
  border: 1px solid var(--t-border);
  font-size: 0.84rem;
}

.pricing-model {
  font-weight: 600;
  color: var(--t-primary-text);
}

.pricing-note {
  flex: 1;
  color: var(--color-text-muted);
  font-size: 0.78rem;
}

.pricing-form-row.tier-row {
  grid-template-columns: auto 1fr 1fr 1fr;
  align-items: center;
  margin-top: 0;
}

.tier-label {
  font-size: 0.8rem;
  color: var(--color-text-muted);
}

.tier-hint {
  margin: -6px 0 12px;
  font-size: 0.76rem;
}

.pricing-tier {
  font-size: 0.78rem;
  color: var(--color-text-muted);
}

.tavily-note {
  display: block;
  margin-top: 4px;
  color: var(--color-text-muted);
  line-height: 1.5;
}
</style>
