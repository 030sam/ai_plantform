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
            <optgroup label="Google Gemini (由新到舊 - 標註免費配額)">
              <option value="gemini-4-hydrogen">Gemini 4 Hydrogen [🎁 免費: 5 RPM / 20 RPD]</option>
              <option value="gemini-4-argon">Gemini 4 Argon [💳 付費限定 0/0/0]</option>
              <option value="gemini-4-carbon">Gemini 4 Carbon [💳 付費限定 0/0/0]</option>
              <option value="gemini-4-neon">Gemini 4 Neon [💳 付費限定 0/0/0]</option>
              <option value="gemma-4-31b">Gemma 4 31B [🎁 免費: 30 RPM / 14.4K RPD]</option>
              <option value="gemma-4-26b">Gemma 4 26B [🎁 免費: 30 RPM / 14.4K RPD]</option>
              <option value="gemini-3.8-flash">Gemini 3.8 Flash [🎁 免費: 5 RPM / 20 RPD]</option>
              <option value="gemini-3.6-flash">Gemini 3.6 Flash [🎁 免費: 5 RPM / 20 RPD]</option>
              <option value="gemini-3.5-flash-lite">Gemini 3.5 Flash Lite [🎁 免費: 15 RPM / 500 RPD]</option>
              <option value="gemini-3.1-flash-lite">Gemini 3.1 Flash Lite [🎁 免費: 15 RPM / 500 RPD]</option>
              <option value="gemini-3.1-pro">Gemini 3.1 Pro [💳 付費限定 0/0/0]</option>
              <option value="gemini-3-flash">Gemini 3 Flash [🎁 免費: 5 RPM / 20 RPD]</option>
              <option value="gemini-2.5-pro">Gemini 2.5 Pro [💳 付費限定 0/0/0]</option>
              <option value="gemini-2.5-flash">Gemini 2.5 Flash [🎁 免費: 5 RPM / 20 RPD]</option>
              <option value="gemini-2.5-flash-lite">Gemini 2.5 Flash Lite [🎁 免費: 10 RPM / 20 RPD]</option>
              <option value="gemini-2.0-flash">Gemini 2.0 Flash [💳 付費限定 0/0/0]</option>
              <option value="gemini-2.0-flash-lite">Gemini 2.0 Flash-Lite [💳 付費限定 0/0/0]</option>
              <option value="gemini-1.5-pro">Gemini 1.5 Pro [💳 付費限定]</option>
              <option value="gemini-1.5-flash">Gemini 1.5 Flash [💳 付費限定]</option>
              <option value="antigravity">Antigravity (Agents) [🎁 免費: 60 RPM / 100 RPD]</option>
              <option value="deep-research-pro-preview">Deep Research Pro [💳 付費限定 0/0/0]</option>
              <option value="gemini-decision-1">Gemini Decision 1 [🎁 免費: 200 RPM / 10K RPD]</option>
              <option value="gemini-robotics-er-2-preview">Gemini Robotics ER 2 [🎁 免費: 5 RPM / 20 RPD]</option>
            </optgroup>
            <optgroup label="Anthropic Claude (由新到舊 - 全系列皆為付費限定)">
              <option value="claude-3-7-sonnet">Claude 3.7 Sonnet [💳 付費限定]</option>
              <option value="claude-3-5-sonnet">Claude 3.5 Sonnet [💳 付費限定]</option>
              <option value="claude-3-5-haiku">Claude 3.5 Haiku [💳 付費限定]</option>
              <option value="claude-3-opus">Claude 3 Opus [💳 付費限定]</option>
              <option value="claude-sonnet-5-5">Claude Sonnet 5.5 [💳 付費限定]</option>
            </optgroup>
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
  max-width: 960px;
  margin: 0 auto;
}

.page-header {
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

.modes-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(420px, 1fr));
  gap: 20px;
}

.mode-card {
  background: #1e293b;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 18px;
  padding: 22px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  box-shadow: 0 10px 25px -5px rgba(0, 0, 0, 0.3);
  transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1);
}

.mode-card:hover {
  border-color: rgba(59, 130, 246, 0.4);
  transform: translateY(-2px);
  box-shadow: 0 14px 30px -5px rgba(0, 0, 0, 0.4);
}

.card-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 14px;
}

.mode-title {
  font-weight: 700;
  font-size: 1.1rem;
  color: #f8fafc;
}

.type-pill {
  background: rgba(15, 23, 42, 0.7);
  border: 1px solid rgba(255, 255, 255, 0.08);
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 0.72rem;
  text-transform: uppercase;
  color: #94a3b8;
  font-weight: 600;
}

.prompt-box {
  background: #111a2e;
  border: 1px solid rgba(255, 255, 255, 0.06);
  border-radius: 12px;
  padding: 14px;
  margin-bottom: 18px;
  flex: 1;
}

.box-label {
  font-size: 0.72rem;
  color: #64748b;
  margin-bottom: 6px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

.prompt-content {
  font-size: 0.85rem;
  color: #cbd5e1;
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-word;
}

.card-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 0.8rem;
  color: var(--color-text-muted);
  border-top: 1px solid rgba(255, 255, 255, 0.06);
  padding-top: 12px;
}

.model-hint {
  color: #38bdf8;
  font-family: var(--font-mono);
  font-size: 0.76rem;
}

.edit-btn {
  padding: 5px 14px;
  border-radius: var(--radius-sm);
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: rgba(255, 255, 255, 0.05);
  color: #f1f5f9;
  cursor: pointer;
  font-size: 0.82rem;
  font-weight: 500;
  transition: all 0.2s;
}

.edit-btn:hover {
  background: rgba(255, 255, 255, 0.12);
  border-color: rgba(255, 255, 255, 0.25);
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
  max-width: 540px;
  width: 90%;
  box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.6);
  color: #f8fafc;
}

.modal h3 {
  font-size: 1.2rem;
  font-weight: 700;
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

.form-group input, .form-group select, .form-group textarea {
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

.form-group input:focus, .form-group select:focus, .form-group textarea:focus {
  border-color: var(--color-primary);
  box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.2);
}

.form-group textarea {
  resize: vertical;
  line-height: 1.5;
}

.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
  margin-top: 24px;
}

.cancel-btn, .confirm-btn {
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

.state-msg {
  text-align: center;
  padding: 60px 20px;
  color: #64748b;
  font-size: 0.95rem;
}
</style>
