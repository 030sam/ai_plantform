<script setup lang="ts">
import { ref, onMounted } from 'vue';

interface APIKeyItem {
  id: number;
  alias: string;
  provider: string;
  key_last4: string;
  base_url?: string | null;
  billing_mode: string;
  is_deleted: boolean;
  data_policy_notice?: string;
  created_at: string;
}

const keys = ref<APIKeyItem[]>([]);
const loading = ref(true);
const showAddModal = ref(false);
const testResult = ref<{ id: number; message: string; ok: boolean } | null>(null);

// 表單輸入
const newAlias = ref('');
const newProvider = ref('gemini');
const newKey = ref('');
const newBaseUrl = ref('');
const newBillingMode = ref('free');
const formError = ref('');

// 軟刪除確認
const deletingKey = ref<APIKeyItem | null>(null);

async function loadKeys() {
  loading.value = true;
  try {
    const res = await fetch('/api/keys');
    if (res.ok) {
      keys.value = await res.json();
    }
  } catch (err) {
    console.error('載入金鑰失敗:', err);
  } finally {
    loading.value = false;
  }
}

async function addKey() {
  formError.value = '';
  if (!newAlias.value.trim() || !newKey.value.trim()) {
    formError.value = '請填寫金鑰別名與 API Key';
    return;
  }

  try {
    const res = await fetch('/api/keys', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        alias: newAlias.value.trim(),
        provider: newProvider.value,
        api_key: newKey.value.trim(),
        base_url: newBaseUrl.value.trim() || null,
        billing_mode: newBillingMode.value,
      }),
    });

    if (res.ok) {
      showAddModal.value = false;
      newAlias.value = '';
      newKey.value = ''; // 依規範即刻清除記憶體明文
      newBaseUrl.value = '';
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

onMounted(loadKeys);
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
            <span>建立時間：{{ new Date(k.created_at).toLocaleDateString() }}</span>
          </div>

          <!-- Q22 免費層條款提示 (僅限 Google / Gemini 之免費層適用) -->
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
        <h3>新增 API 金鑰</h3>
        <p class="modal-sub">金鑰在後端即刻以 Fernet 加密，密文儲存於 MySQL。</p>

        <div v-if="formError" class="form-error">{{ formError }}</div>

        <div class="form-group">
          <label>金鑰別名 (例如: Gemini 個人)：</label>
          <input v-model="newAlias" type="text" placeholder="別名" />
        </div>

        <div class="form-group">
          <label>供應商：</label>
          <select v-model="newProvider">
            <option value="gemini">Google Gemini</option>
            <option value="anthropic">Anthropic Claude</option>
            <option value="custom">自架 / OpenAI 相容 API</option>
          </select>
        </div>

        <div class="form-group">
          <label>自架 API 位置 (Base URL，選填)：</label>
          <input
            v-model="newBaseUrl"
            type="url"
            placeholder="例如：http://127.0.0.1:11434/v1（使用官方雲端請留空）"
          />
        </div>

        <div class="form-group">
          <label>費用模式：</label>
          <select v-model="newBillingMode">
            <option value="free">免費額度 (Free Tier - 以 Rate Limit 管控)</option>
            <option value="paid">付費帳號 (Paid Tier - 適用金額上限)</option>
          </select>
          <small v-if="newProvider === 'gemini' && newBillingMode === 'free'" style="color: #d97706; display: block; margin-top: 4px;">
            💡 依 Google 官方條款，Gemini 免費層內容可能被用於改善 Google 產品與服務。
          </small>
        </div>

        <div class="form-group">
          <label>API Key 明文 (送出後即刻自前端抹除)：</label>
          <input v-model="newKey" type="password" placeholder="AIzaSy... 或 sk-ant-..." />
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
  color: #f8fafc;
}

.subtitle {
  color: var(--color-text-muted);
  font-size: 0.88rem;
  margin-top: 4px;
}

.add-btn {
  padding: 10px 18px;
  background: var(--color-primary-gradient);
  color: white;
  border: 1px solid rgba(255, 255, 255, 0.15);
  border-radius: var(--radius-md);
  cursor: pointer;
  font-weight: 600;
  font-size: 0.88rem;
  display: flex;
  align-items: center;
  gap: 6px;
  box-shadow: 0 4px 14px rgba(37, 99, 235, 0.35);
  transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1);
}

.add-btn:hover {
  transform: translateY(-1px);
  box-shadow: 0 6px 18px rgba(37, 99, 235, 0.45);
}

.keys-list {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.key-card {
  background: #1e293b;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 18px;
  padding: 18px 22px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  box-shadow: 0 8px 24px -4px rgba(0, 0, 0, 0.25);
  transition: all 0.2s ease;
}

.key-card:hover {
  border-color: rgba(59, 130, 246, 0.4);
  transform: translateY(-2px);
  box-shadow: 0 12px 28px -4px rgba(0, 0, 0, 0.35);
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
  color: #f8fafc;
}

.provider-pill {
  background: rgba(15, 23, 42, 0.8);
  border: 1px solid rgba(255, 255, 255, 0.08);
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 0.72rem;
  text-transform: uppercase;
  color: #94a3b8;
  font-weight: 600;
}

.tier-pill.free {
  background: rgba(16, 185, 129, 0.15);
  color: #34d399;
  border: 1px solid rgba(16, 185, 129, 0.3);
  font-size: 0.72rem;
  padding: 2px 8px;
  border-radius: 6px;
  font-weight: 600;
}

.tier-pill.paid {
  background: rgba(59, 130, 246, 0.15);
  color: #60a5fa;
  border: 1px solid rgba(59, 130, 246, 0.3);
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
  background: #0f172a;
  border: 1px solid rgba(255, 255, 255, 0.08);
  padding: 2px 6px;
  border-radius: 4px;
  color: #38bdf8;
}

.policy-notice {
  margin-top: 10px;
  font-size: 0.78rem;
  color: #fbbf24;
  background: rgba(245, 158, 11, 0.12);
  border: 1px solid rgba(245, 158, 11, 0.25);
  padding: 6px 12px;
  border-radius: 8px;
  display: inline-block;
}

.test-alert {
  margin-top: 10px;
  font-size: 0.82rem;
  padding: 6px 12px;
  border-radius: 8px;
  background: rgba(239, 68, 68, 0.15);
  color: #f87171;
  border: 1px solid rgba(239, 68, 68, 0.3);
}

.test-alert.ok {
  background: rgba(16, 185, 129, 0.15);
  color: #34d399;
  border-color: rgba(16, 185, 129, 0.3);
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
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid rgba(255, 255, 255, 0.1);
  color: #f1f5f9;
}

.test-btn:hover {
  background: rgba(255, 255, 255, 0.1);
  border-color: rgba(255, 255, 255, 0.2);
}

.delete-btn {
  background: rgba(239, 68, 68, 0.1);
  border: 1px solid rgba(239, 68, 68, 0.25);
  color: #f87171;
}

.delete-btn:hover {
  background: rgba(239, 68, 68, 0.2);
  border-color: rgba(239, 68, 68, 0.4);
}

.modal-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.65);
  backdrop-filter: blur(8px);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 100;
}

.modal {
  background: #0f172a;
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 20px;
  padding: 28px;
  max-width: 500px;
  width: 90%;
  box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.6);
  color: #f8fafc;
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
  color: #cbd5e1;
}

.form-group input, .form-group select {
  width: 100%;
  padding: 10px 14px;
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: var(--radius-sm);
  background: #131c2e;
  color: #f8fafc;
  font-family: inherit;
  font-size: 0.88rem;
  outline: none;
  transition: border-color 0.2s;
}

.form-group input:focus, .form-group select:focus {
  border-color: var(--color-primary);
  box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.2);
}

.form-error {
  background: rgba(239, 68, 68, 0.15);
  color: #f87171;
  border: 1px solid rgba(239, 68, 68, 0.3);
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
  background: rgba(255, 255, 255, 0.08);
  color: #cbd5e1;
}

.cancel-btn:hover {
  background: rgba(255, 255, 255, 0.12);
}

.confirm-btn {
  background: var(--color-primary-gradient);
  color: white;
  box-shadow: 0 4px 12px rgba(37, 99, 235, 0.35);
}

.confirm-btn:hover {
  box-shadow: 0 6px 16px rgba(37, 99, 235, 0.45);
}

.danger-btn {
  background: linear-gradient(135deg, #ef4444, #dc2626);
  color: white;
  box-shadow: 0 4px 12px rgba(239, 68, 68, 0.35);
}

.warning-text {
  font-size: 0.88rem;
  line-height: 1.6;
  color: #fdba74;
  background: rgba(245, 158, 11, 0.12);
  border: 1px solid rgba(245, 158, 11, 0.25);
  padding: 14px;
  border-radius: var(--radius-md);
  margin-bottom: 14px;
}
</style>
