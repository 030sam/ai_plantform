<script setup lang="ts">
import { ref, onMounted } from 'vue';
import ThinkingSettingsPanel from '../components/ThinkingSettingsPanel.vue';

interface ChatModeItem {
  /** null：新增中的模式（還沒存） */
  id: number | null;
  name: string;
  mode_type: string;
  system_prompt: string;
  default_model?: string;
  default_api_key_id?: number;
}

const modes = ref<ChatModeItem[]>([]);
const loading = ref(true);
const editingMode = ref<ChatModeItem | null>(null);
// D-055：載入、儲存、刪除失敗時要顯示出來（原本只寫在 console，看起來像按了沒反應）
const pageError = ref('');
const modalError = ref('');
const saving = ref(false);
const confirmDeleteId = ref<number | null>(null);

async function errorText(res: Response, fallback: string): Promise<string> {
  try {
    const body = await res.json();
    const detail = body?.detail;
    if (typeof detail === 'string') return `${fallback}：${detail}`;
    if (detail?.error?.message) return `${fallback}：${detail.error.message}`;
  } catch {
    // ignore
  }
  return `${fallback}（HTTP ${res.status}）`;
}

async function loadModes() {
  loading.value = true;
  try {
    const res = await fetch('/api/modes');
    if (res.ok) {
      modes.value = await res.json();
      pageError.value = '';
    } else {
      pageError.value = await errorText(res, '載入模式失敗');
    }
  } catch (err) {
    console.error('載入模式失敗:', err);
    pageError.value = '載入模式失敗：連不到後端';
  } finally {
    loading.value = false;
  }
}

function openEdit(mode: ChatModeItem) {
  modalError.value = '';
  editingMode.value = { ...mode };
}

function openCreate() {
  modalError.value = '';
  editingMode.value = {
    id: null,
    name: '',
    mode_type: 'custom',
    system_prompt: '',
    default_model: 'gemini-3.5-flash-lite',
  };
}

async function saveMode() {
  const mode = editingMode.value;
  if (!mode || saving.value) return;
  if (!mode.name.trim()) {
    modalError.value = '請輸入模式名稱';
    return;
  }
  saving.value = true;
  modalError.value = '';
  try {
    const isNew = mode.id === null;
    const res = await fetch(isNew ? '/api/modes' : `/api/modes/${mode.id}`, {
      method: isNew ? 'POST' : 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: mode.name.trim(),
        ...(isNew ? { mode_type: 'custom' } : {}),
        system_prompt: mode.system_prompt,
        default_model: mode.default_model,
      }),
    });
    if (res.ok) {
      editingMode.value = null;
      await loadModes();
    } else {
      modalError.value = await errorText(res, '儲存失敗');
    }
  } catch (err) {
    console.error('儲存模式失敗:', err);
    modalError.value = '儲存失敗：連不到後端';
  } finally {
    saving.value = false;
  }
}

async function deleteMode(mode: ChatModeItem) {
  if (mode.id === null) return;
  if (confirmDeleteId.value !== mode.id) {
    // 第一次按只切換成「確定刪除？」，再按一次才刪
    confirmDeleteId.value = mode.id;
    return;
  }
  confirmDeleteId.value = null;
  try {
    const res = await fetch(`/api/modes/${mode.id}`, { method: 'DELETE' });
    if (res.ok || res.status === 204) {
      pageError.value = '';
      await loadModes();
    } else {
      pageError.value = await errorText(res, '刪除失敗');
    }
  } catch (err) {
    console.error('刪除模式失敗:', err);
    pageError.value = '刪除失敗：連不到後端';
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
        <p class="subtitle usage-hint" data-testid="modes-usage-hint">
          在「對話」頁上方的「模式」選單替每個對話選擇模式，送出時才會帶入它的 System Prompt。
          預設模型目前只是備註，不會自動切換模型。
        </p>
      </div>
      <button type="button" class="edit-btn add-mode-btn" data-testid="add-mode-btn" @click="openCreate">＋ 新增模式</button>
    </header>

    <div v-if="pageError" class="page-error" role="alert" data-testid="modes-page-error">{{ pageError }}</div>

    <div v-if="loading" class="state-msg">載入中...</div>

    <div v-else class="modes-grid">
      <div v-for="m in modes" :key="m.id ?? 'new'" class="mode-card">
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
          <div class="foot-actions">
            <button
              type="button"
              :class="['edit-btn', 'delete-btn', { confirming: confirmDeleteId === m.id }]"
              data-testid="delete-mode-btn"
              @click="deleteMode(m)"
            >
              {{ confirmDeleteId === m.id ? '確定刪除？' : '刪除' }}
            </button>
            <button class="edit-btn" @click="openEdit(m)">編輯</button>
          </div>
        </div>
      </div>
    </div>

    <!-- D-072：思考模式設定（模型能不能思考、強制使用思考模式） -->
    <ThinkingSettingsPanel />

    <!-- 編輯 Modal -->
    <div v-if="editingMode" class="modal-backdrop">
      <div class="modal">
        <h3>{{ editingMode.id === null ? '新增模式' : `編輯「${editingMode.name}」模式` }}</h3>
        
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
              <option value="claude-fable-5-2">Claude Fable 5.2 [💳 付費限定]</option>
              <option value="claude-mythos-5-2">Claude Mythos 5.2 [💳 付費限定]</option>
              <option value="claude-fable-5-1">Claude Fable 5.1 [💳 付費限定]</option>
              <option value="claude-mythos-5-1">Claude Mythos 5.1 [💳 付費限定]</option>
              <option value="claude-fable-5">Claude Fable 5 [💳 付費限定]</option>
              <option value="claude-mythos-5">Claude Mythos 5 [💳 付費限定]</option>
              <option value="claude-opus-5-5">Claude Opus 5.5 [💳 付費限定]</option>
              <option value="claude-opus-5">Claude Opus 5 [💳 付費限定]</option>
              <option value="claude-opus-4-8">Claude Opus 4.8 [💳 付費限定]</option>
              <option value="claude-opus-4-7">Claude Opus 4.7 [💳 付費限定]</option>
              <option value="claude-opus-4-6">Claude Opus 4.6 [💳 付費限定]</option>
              <option value="claude-sonnet-5-5">Claude Sonnet 5.5 [💳 付費限定]</option>
              <option value="claude-sonnet-5">Claude Sonnet 5 [💳 付費限定]</option>
              <option value="claude-sonnet-4-6">Claude Sonnet 4.6 [💳 付費限定]</option>
              <option value="claude-haiku-5-5">Claude Haiku 5.5 [💳 付費限定]</option>
              <option value="claude-haiku-4-5">Claude Haiku 4.5 [💳 付費限定]</option>
            </optgroup>
          </select>
        </div>

        <div class="form-group">
          <label>系統提示詞 (System Prompt)：</label>
          <textarea v-model="editingMode.system_prompt" rows="5"></textarea>
        </div>

        <div v-if="modalError" class="page-error" role="alert" data-testid="mode-save-error">{{ modalError }}</div>

        <div class="modal-actions">
          <button class="cancel-btn" @click="editingMode = null">取消</button>
          <button class="confirm-btn" :disabled="saving" @click="saveMode">
            {{ editingMode.id === null ? '建立模式' : '儲存變更' }}
          </button>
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
  color: var(--t-text);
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
  background: var(--t-panel);
  border: 1px solid var(--t-border);
  border-radius: 18px;
  padding: 22px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  box-shadow: var(--t-shadow-card);
  transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1);
}

.mode-card:hover {
  border-color: var(--t-border-accent);
  transform: translateY(-2px);
  box-shadow: var(--t-shadow-card-hover);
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
  color: var(--t-text);
}

.type-pill {
  background: var(--t-input-bg);
  border: 1px solid var(--t-border);
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 0.72rem;
  text-transform: uppercase;
  color: var(--t-text-muted);
  font-weight: 600;
}

.prompt-box {
  background: var(--t-input-bg);
  border: 1px solid var(--t-border);
  border-radius: 12px;
  padding: 14px;
  margin-bottom: 18px;
  flex: 1;
}

.box-label {
  font-size: 0.72rem;
  color: var(--t-text-subtle);
  margin-bottom: 6px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

.prompt-content {
  font-size: 0.85rem;
  color: var(--t-text-soft);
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
  border-top: 1px solid var(--t-border);
  padding-top: 12px;
}

.model-hint {
  color: var(--t-code-accent);
  font-family: var(--font-mono);
  font-size: 0.76rem;
}

.edit-btn {
  padding: 5px 14px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--t-border-strong);
  background: var(--t-surface-2);
  color: var(--t-text);
  cursor: pointer;
  font-size: 0.82rem;
  font-weight: 500;
  transition: all 0.2s;
}

.edit-btn:hover {
  background: var(--t-hover-fill);
  border-color: var(--t-border-strong);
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
  max-width: 540px;
  width: 90%;
  box-shadow: var(--t-shadow-pop);
  color: var(--t-text);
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
  color: var(--t-text-soft);
}

.form-group input, .form-group select, .form-group textarea {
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

.form-group input:focus, .form-group select:focus, .form-group textarea:focus {
  border-color: var(--color-primary);
  box-shadow: 0 0 0 3px var(--t-ring);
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

.page-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
}

.usage-hint {
  font-size: 0.8rem;
}

.add-mode-btn {
  flex-shrink: 0;
}

.foot-actions {
  display: flex;
  gap: 8px;
}

.delete-btn.confirming {
  border-color: var(--t-err-border);
  color: var(--t-err-fg);
}

.page-error {
  margin-bottom: 16px;
  padding: 10px 14px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--t-err-border);
  background: var(--t-err-bg);
  color: var(--t-err-fg);
  font-size: 0.85rem;
}

.state-msg {
  text-align: center;
  padding: 60px 20px;
  color: var(--t-text-subtle);
  font-size: 0.95rem;
}
</style>
