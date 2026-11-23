<script setup lang="ts">
import { ref, onMounted } from 'vue';

interface APIKeyItem {
  id: number;
  alias: string;
  provider: string;
  key_last4: string;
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
        billing_mode: newBillingMode.value,
      }),
    });

    if (res.ok) {
      showAddModal.value = false;
      newAlias.value = '';
      newKey.value = ''; // 依規範即刻清除記憶體明文
      await loadKeys();
    } else {
      const err = await res.json();
      formError.value = err.detail || '新增失敗';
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
    const data = await res.json();
    testResult.value = {
      id,
      message: data.message,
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
            <span>建立時間：{{ new Date(k.created_at).toLocaleDateString() }}</span>
          </div>

          <!-- Q22 免費層條款提示 -->
          <div v-if="k.data_policy_notice" class="policy-notice">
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
          </select>
        </div>

        <div class="form-group">
          <label>費用模式：</label>
          <select v-model="newBillingMode">
            <option value="free">免費額度 (Free Tier - 以 Rate Limit 管控)</option>
            <option value="paid">付費帳號 (Paid Tier - 適用金額上限)</option>
          </select>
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
  max-width: 900px;
  margin: 0 auto;
}

.page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 24px;
}

.page-header h2 {
  font-size: 1.5rem;
}

.subtitle {
  color: var(--color-text-muted);
  font-size: 0.9rem;
}

.add-btn {
  padding: 8px 16px;
  background-color: var(--color-primary);
  color: white;
  border: none;
  border-radius: var(--radius-md);
  cursor: pointer;
  font-weight: 500;
}

.keys-list {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.key-card {
  background-color: var(--color-bg-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: 16px 20px;
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.key-title-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 6px;
}

.key-name {
  font-weight: 600;
  font-size: 1.05rem;
}

.provider-pill {
  background-color: var(--color-bg-base);
  padding: 2px 6px;
  border-radius: var(--radius-sm);
  font-size: 0.75rem;
  text-transform: uppercase;
}

.tier-pill.free {
  background-color: #fef3c7;
  color: #b45309;
  font-size: 0.75rem;
  padding: 2px 6px;
  border-radius: var(--radius-sm);
}

.tier-pill.paid {
  background-color: #dbeafe;
  color: #1e40af;
  font-size: 0.75rem;
  padding: 2px 6px;
  border-radius: var(--radius-sm);
}

.key-meta {
  font-size: 0.85rem;
  color: var(--color-text-muted);
  display: flex;
  gap: 16px;
}

.key-meta code {
  font-family: var(--font-mono);
  background-color: var(--color-bg-base);
  padding: 2px 4px;
  border-radius: 2px;
}

.policy-notice {
  margin-top: 8px;
  font-size: 0.8rem;
  color: var(--color-warning);
}

.test-alert {
  margin-top: 8px;
  font-size: 0.85rem;
  padding: 4px 8px;
  border-radius: var(--radius-sm);
  background-color: #fee2e2;
  color: var(--color-error);
}

.test-alert.ok {
  background-color: #dcfce7;
  color: var(--color-success);
}

.key-actions {
  display: flex;
  gap: 8px;
}

.test-btn, .delete-btn {
  padding: 6px 12px;
  border-radius: var(--radius-md);
  border: 1px solid var(--color-border);
  background-color: var(--color-bg-surface);
  cursor: pointer;
  font-size: 0.85rem;
}

.delete-btn {
  color: var(--color-error);
  border-color: #fca5a5;
}

.delete-btn:hover {
  background-color: #fef2f2;
}

.modal-backdrop {
  position: fixed;
  inset: 0;
  background-color: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 100;
}

.modal {
  background-color: var(--color-bg-surface);
  border-radius: var(--radius-lg);
  padding: 28px;
  max-width: 480px;
  width: 90%;
  box-shadow: 0 10px 25px rgba(0, 0, 0, 0.2);
}

.modal h3 {
  margin-bottom: 6px;
}

.modal-sub {
  font-size: 0.85rem;
  color: var(--color-text-muted);
  margin-bottom: 20px;
}

.form-group {
  margin-bottom: 16px;
}

.form-group label {
  display: block;
  font-size: 0.85rem;
  margin-bottom: 6px;
  font-weight: 500;
}

.form-group input, .form-group select {
  width: 100%;
  padding: 8px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background-color: var(--color-bg-base);
  color: var(--color-text-main);
  font-family: inherit;
}

.form-error {
  background-color: #fee2e2;
  color: var(--color-error);
  padding: 8px 12px;
  border-radius: var(--radius-md);
  font-size: 0.85rem;
  margin-bottom: 16px;
}

.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 24px;
}

.cancel-btn, .confirm-btn, .danger-btn {
  padding: 8px 16px;
  border-radius: var(--radius-md);
  border: none;
  cursor: pointer;
  font-weight: 500;
}

.cancel-btn {
  background-color: var(--color-bg-base);
  color: var(--color-text-main);
}

.confirm-btn {
  background-color: var(--color-primary);
  color: white;
}

.danger-btn {
  background-color: var(--color-error);
  color: white;
}

.warning-text {
  font-size: 0.9rem;
  line-height: 1.6;
  color: var(--color-text-main);
  background-color: #fff7ed;
  border: 1px solid #ffedd5;
  padding: 12px;
  border-radius: var(--radius-md);
}
</style>
