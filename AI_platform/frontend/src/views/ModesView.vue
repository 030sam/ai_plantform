<script setup lang="ts">
import { ref, onMounted } from 'vue';

interface ChatModeItem {
  id: number;
  name: string;
  mode_type: string;
  system_prompt: string;
  default_model?: string;
  default_api_key_id?: number;
}

const modes = ref<ChatModeItem[]>([]);
const loading = ref(true);
const editingMode = ref<ChatModeItem | null>(null);

async function loadModes() {
  loading.value = true;
  try {
    const res = await fetch('/api/modes');
    if (res.ok) {
      modes.value = await res.json();
    }
  } catch (err) {
    console.error('載入模式失敗:', err);
  } finally {
    loading.value = false;
  }
}

function openEdit(mode: ChatModeItem) {
  editingMode.value = { ...mode };
}

async function saveMode() {
  if (!editingMode.value) return;
  try {
    const res = await fetch(`/api/modes/${editingMode.value.id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: editingMode.value.name,
        system_prompt: editingMode.value.system_prompt,
        default_model: editingMode.value.default_model,
      }),
    });
    if (res.ok) {
      editingMode.value = null;
      await loadModes();
    }
  } catch (err) {
    console.error('儲存模式失敗:', err);
  }
}

onMounted(loadModes);
</script>

<template>
  <div class="modes-page">
    <header class="page-header">
      <div>
        <h2>對話模式管理</h2>
        <p class="subtitle">自訂各場景專用模式與預設提示詞 (System Prompt)</p>
      </div>
    </header>

    <div v-if="loading" class="state-msg">載入中...</div>

    <div v-else class="modes-grid">
      <div v-for="m in modes" :key="m.id" class="mode-card">
        <div class="card-head">
          <span class="mode-title">{{ m.name }}</span>
          <span class="type-pill">{{ m.mode_type }}</span>
        </div>

        <div class="prompt-box">
          <div class="box-label">System Prompt:</div>
          <div class="prompt-content">{{ m.system_prompt || '(無預設提示詞)' }}</div>
        </div>

        <div class="card-foot">
          <span class="model-hint">預設模型: {{ m.default_model || 'gemini-3.5-flash-lite' }}</span>
          <button class="edit-btn" @click="openEdit(m)">編輯</button>
        </div>
      </div>
    </div>

    <!-- 編輯 Modal -->
    <div v-if="editingMode" class="modal-backdrop">
      <div class="modal">
        <h3>編輯「{{ editingMode.name }}」模式</h3>
        
        <div class="form-group">
          <label>模式名稱：</label>
          <input v-model="editingMode.name" type="text" />
        </div>

        <div class="form-group">
          <label>預設模型：</label>
          <select v-model="editingMode.default_model">
            <option value="gemini-3.5-flash-lite">Gemini 3.5 Flash-Lite</option>
            <option value="claude-sonnet-5-5">Claude Sonnet 5.5</option>
          </select>
        </div>

        <div class="form-group">
          <label>系統提示詞 (System Prompt)：</label>
          <textarea v-model="editingMode.system_prompt" rows="5"></textarea>
        </div>

        <div class="modal-actions">
          <button class="cancel-btn" @click="editingMode = null">取消</button>
          <button class="confirm-btn" @click="saveMode">儲存變更</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.modes-page {
  padding: 32px 40px;
  max-width: 900px;
  margin: 0 auto;
}

.page-header {
  margin-bottom: 24px;
}

.page-header h2 {
  font-size: 1.5rem;
}

.subtitle {
  color: var(--color-text-muted);
  font-size: 0.9rem;
}

.modes-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(380px, 1fr));
  gap: 20px;
}

.mode-card {
  background-color: var(--color-bg-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: 20px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
}

.card-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
}

.mode-title {
  font-weight: 600;
  font-size: 1.1rem;
}

.type-pill {
  background-color: var(--color-bg-base);
  padding: 2px 6px;
  border-radius: var(--radius-sm);
  font-size: 0.75rem;
  text-transform: uppercase;
}

.prompt-box {
  background-color: var(--color-bg-base);
  border-radius: var(--radius-md);
  padding: 12px;
  margin-bottom: 16px;
  flex: 1;
}

.box-label {
  font-size: 0.75rem;
  color: var(--color-text-subtle);
  margin-bottom: 4px;
  font-weight: 500;
}

.prompt-content {
  font-size: 0.85rem;
  color: var(--color-text-main);
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
}

.card-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 0.8rem;
  color: var(--color-text-muted);
}

.edit-btn {
  padding: 4px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--color-border);
  background-color: var(--color-bg-surface);
  cursor: pointer;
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
  max-width: 520px;
  width: 90%;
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

.form-group input, .form-group select, .form-group textarea {
  width: 100%;
  padding: 8px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background-color: var(--color-bg-base);
  color: var(--color-text-main);
  font-family: inherit;
  font-size: 0.9rem;
}

.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 24px;
}

.cancel-btn, .confirm-btn {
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
</style>
