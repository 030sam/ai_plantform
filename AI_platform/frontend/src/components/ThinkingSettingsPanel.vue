<script setup lang="ts">
/**
 * D-072：思考模式設定（放在「模式設定」頁，不在對話室）
 * - 雲端模型：列出內建模型能不能思考、「思考：關」的實際效果；會思考的模型可勾「強制使用思考模式」（每次都思考，對話室的開關鎖定為「強制開」）。
 * - 自架模型：伺服器常常查不到思考能力（舊版 LM Studio、vLLM 等），可輸入模型名稱強制開啟，
 *   後端會送 chat_template_kwargs.enable_thinking=true。對話室的一次性提示「前往設定」會把模型名稱帶過來。
 * 設定存在後端 storage/settings/thinking_models.json（不進版控）。
 */
import { computed, onMounted, ref } from 'vue';
import { ALL_MODELS } from '../utils/modelCatalog';
import {
  clearThinkingCatalogCache,
  fetchForcedThinking,
  fetchThinkingCatalog,
  setForcedThinking,
  thinkingBadgeLabel,
  type ThinkingCatalogItem,
  type ThinkingOffEffect,
} from '../api/thinking';

/** 與 ChatView.vue 相同：對話室提示「前往設定」時帶過來的自架模型名稱 */
const PREFILL_KEY = 'ai_platform_thinking_settings_prefill';
const MAX_MODEL_NAME_LENGTH = 255;

const loading = ref(true);
const loadError = ref('');
const saveError = ref('');
const savingModel = ref('');
const catalog = ref<Map<string, ThinkingCatalogItem>>(new Map());
const forcedSelfHosted = ref<string[]>([]);
const selfHostedInput = ref('');
const highlightModel = ref('');

const cloudRows = computed(() => {
  const groups: { title: string; rows: { id: string; name: string; info: ThinkingCatalogItem | null }[] }[] = [
    { title: 'Google Gemini', rows: [] },
    { title: 'Anthropic Claude', rows: [] },
  ];
  ALL_MODELS.gemini.forEach(m => groups[0].rows.push({ id: m.id, name: m.name, info: catalog.value.get(m.id) ?? null }));
  ALL_MODELS.anthropic.forEach(m => groups[1].rows.push({ id: m.id, name: m.name, info: catalog.value.get(m.id) ?? null }));
  return groups;
});

const OFF_EFFECT_TEXT: Record<ThinkingOffEffect, string> = {
  off: '關＝不思考',
  minimum: '關＝降到最低思考量',
  default: '關＝模型照預設',
  locked: '一定會思考',
};

function offEffectText(info: ThinkingCatalogItem | null): string {
  if (!info || !info.supports_thinking) return '—';
  if (info.forced) return '已強制開啟';
  return OFF_EFFECT_TEXT[info.off_effect] ?? '';
}

/** 本來就無法關閉（不是使用者強制的）的模型，不需要再勾 */
function forceDisabled(info: ThinkingCatalogItem | null): boolean {
  if (!info || !info.supports_thinking) return true;
  return !info.can_disable && !info.forced;
}

async function loadAll() {
  loading.value = true;
  loadError.value = '';
  try {
    const [list, forced] = await Promise.all([fetchThinkingCatalog(), fetchForcedThinking()]);
    catalog.value = new Map(list.map(item => [item.model, item]));
    forcedSelfHosted.value = forced.self_hosted;
  } catch (err: any) {
    loadError.value = err?.message || '讀取思考模式設定失敗';
  } finally {
    loading.value = false;
  }
}

async function toggleCloud(modelId: string, force: boolean) {
  saveError.value = '';
  savingModel.value = modelId;
  try {
    await setForcedThinking(modelId, 'cloud', force);
    clearThinkingCatalogCache();
    const list = await fetchThinkingCatalog();
    catalog.value = new Map(list.map(item => [item.model, item]));
  } catch (err: any) {
    saveError.value = err?.message || '儲存失敗';
  } finally {
    savingModel.value = '';
  }
}

async function addSelfHosted() {
  const name = selfHostedInput.value.trim();
  saveError.value = '';
  if (!name) {
    saveError.value = '請輸入自架模型名稱（與模型選擇器「自架 API」填的名稱相同，例如 google/gemma-4-e2b）';
    return;
  }
  if (name.length > MAX_MODEL_NAME_LENGTH) {
    saveError.value = `模型名稱太長（最多 ${MAX_MODEL_NAME_LENGTH} 字）`;
    return;
  }
  savingModel.value = name;
  try {
    const forced = await setForcedThinking(name, 'self_hosted', true);
    forcedSelfHosted.value = forced.self_hosted;
    selfHostedInput.value = '';
    highlightModel.value = name;
  } catch (err: any) {
    saveError.value = err?.message || '儲存失敗';
  } finally {
    savingModel.value = '';
  }
}

async function removeSelfHosted(name: string) {
  saveError.value = '';
  savingModel.value = name;
  try {
    const forced = await setForcedThinking(name, 'self_hosted', false);
    forcedSelfHosted.value = forced.self_hosted;
  } catch (err: any) {
    saveError.value = err?.message || '儲存失敗';
  } finally {
    savingModel.value = '';
  }
}

onMounted(() => {
  try {
    const prefill = sessionStorage.getItem(PREFILL_KEY);
    if (prefill) {
      selfHostedInput.value = prefill;
      highlightModel.value = prefill;
      sessionStorage.removeItem(PREFILL_KEY);
    }
  } catch {
    // ignore
  }
  void loadAll();
});
</script>

<template>
  <section class="thinking-settings" data-testid="thinking-settings">
    <header class="ts-header">
      <h2>思考模式設定</h2>
      <p class="ts-sub">
        查看每個模型能不能「先思考再回答」，並可強制某些模型每次都思考（對話室的開關會顯示「思考：強制開」）。
        思考會比較慢，思考內容也算輸出 Token。
      </p>
    </header>

    <div v-if="loadError" class="ts-error" role="alert">{{ loadError }}</div>
    <div v-if="saveError" class="ts-error" role="alert" data-testid="thinking-settings-error">{{ saveError }}</div>

    <div class="ts-card">
      <h3>自架模型（LM Studio、Ollama、vLLM…）</h3>
      <p class="ts-note">
        系統會先問自架伺服器這個模型會不會思考；查不到時對話室不會出現「思考」開關。
        如果你確定模型會思考（例如 Qwen3、DeepSeek-R1、Gemma 4），在這裡輸入模型名稱強制開啟，系統會要求伺服器開啟思考。
        模型其實不會思考時，回答不受影響，只是不會出現思考過程。
      </p>
      <div class="ts-add-row">
        <input
          v-model="selfHostedInput"
          type="text"
          class="ts-input"
          data-testid="thinking-self-hosted-input"
          placeholder="自架模型名稱，例如 google/gemma-4-e2b 或 qwen3:8b"
          :maxlength="MAX_MODEL_NAME_LENGTH"
          @keydown.enter.prevent="addSelfHosted"
        />
        <button
          type="button"
          class="ts-btn primary"
          data-testid="thinking-self-hosted-add"
          :disabled="!!savingModel"
          @click="addSelfHosted"
        >
          強制使用思考模式
        </button>
      </div>
      <ul v-if="forcedSelfHosted.length" class="ts-forced-list">
        <li
          v-for="name in forcedSelfHosted"
          :key="name"
          :class="{ highlight: name === highlightModel }"
          data-testid="thinking-self-hosted-item"
        >
          <span class="ts-model-name">{{ name }}</span>
          <span class="ts-pill yes">🧠 強制思考</span>
          <button type="button" class="ts-btn" :disabled="savingModel === name" @click="removeSelfHosted(name)">取消</button>
        </li>
      </ul>
      <p v-else-if="!loading" class="ts-empty">目前沒有強制開啟思考的自架模型。</p>
    </div>

    <div class="ts-card">
      <h3>雲端模型</h3>
      <p class="ts-note">
        依模型資料判斷（不會發訊息測試）。勾選「強制使用思考」後，對話室不能再關掉這個模型的思考；
        本來就一定會思考的模型不需要勾。沒有思考模式的模型不能強制開啟。
      </p>
      <div v-if="loading" class="ts-empty">載入中...</div>
      <template v-else>
        <div v-for="group in cloudRows" :key="group.title" class="ts-group">
          <div class="ts-group-title">{{ group.title }}</div>
          <div
            v-for="row in group.rows"
            :key="row.id"
            class="ts-row"
            data-testid="thinking-cloud-row"
            :data-model="row.id"
          >
            <span class="ts-model-name" :title="row.id">{{ row.name }}</span>
            <span :class="['ts-pill', row.info?.supports_thinking ? 'yes' : 'no']">
              🧠 {{ row.info ? thinkingBadgeLabel(row.info) : '未知' }}
            </span>
            <span class="ts-effect">{{ offEffectText(row.info) }}</span>
            <label class="ts-check" :class="{ disabled: forceDisabled(row.info) }">
              <input
                type="checkbox"
                :checked="!!row.info?.forced"
                :disabled="forceDisabled(row.info) || savingModel === row.id"
                data-testid="thinking-cloud-force"
                @change="toggleCloud(row.id, ($event.target as HTMLInputElement).checked)"
              />
              強制使用思考
            </label>
          </div>
        </div>
      </template>
    </div>
  </section>
</template>

<style scoped>
.thinking-settings {
  margin-top: 40px;
}

.ts-header h2 {
  font-size: 1.3rem;
  font-weight: 700;
  color: var(--t-text);
}

.ts-sub,
.ts-note {
  color: var(--t-text-muted);
  font-size: 0.85rem;
  margin-top: 4px;
  line-height: 1.6;
}

.ts-card {
  background: var(--t-panel);
  border: 1px solid var(--t-border);
  border-radius: 18px;
  padding: 20px 22px;
  margin-top: 18px;
}

.ts-card h3 {
  font-size: 1rem;
  font-weight: 700;
  color: var(--t-text);
}

.ts-error {
  margin-top: 12px;
  padding: 10px 14px;
  border-radius: 10px;
  background: var(--t-err-bg);
  border: 1px solid var(--t-err-border);
  color: var(--t-err-fg);
  font-size: 0.85rem;
}

.ts-add-row {
  display: flex;
  gap: 10px;
  margin-top: 12px;
}

.ts-input {
  flex: 1;
  min-width: 0;
  background: var(--t-input-bg);
  border: 1px solid var(--t-border-strong);
  border-radius: 10px;
  padding: 8px 12px;
  color: var(--t-text);
  font-size: 0.88rem;
}

.ts-btn {
  border: 1px solid var(--t-border-strong);
  background: transparent;
  color: var(--t-text-soft);
  border-radius: 10px;
  padding: 7px 14px;
  font-size: 0.85rem;
  cursor: pointer;
  white-space: nowrap;
}

.ts-btn.primary {
  background: var(--t-primary);
  border-color: var(--t-primary);
  color: var(--t-on-primary);
  font-weight: 600;
}

.ts-btn:disabled {
  opacity: 0.55;
  cursor: default;
}

.ts-forced-list {
  list-style: none;
  margin: 14px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.ts-forced-list li {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  border-radius: 10px;
  background: var(--t-input-bg);
  border: 1px solid var(--t-border);
}

.ts-forced-list li.highlight {
  border-color: var(--t-border-accent);
}

.ts-forced-list .ts-model-name {
  flex: 1;
}

.ts-empty {
  color: var(--t-text-muted);
  font-size: 0.85rem;
  margin-top: 12px;
}

.ts-group {
  margin-top: 14px;
}

.ts-group-title {
  font-size: 0.8rem;
  font-weight: 700;
  color: var(--t-text-muted);
  margin-bottom: 6px;
}

.ts-row {
  display: grid;
  grid-template-columns: minmax(0, 1.6fr) auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
  padding: 7px 10px;
  border-radius: 8px;
}

.ts-row:nth-child(even) {
  background: var(--t-surface-2);
}

.ts-model-name {
  color: var(--t-text);
  font-size: 0.88rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ts-pill {
  font-size: 0.72rem;
  padding: 2px 8px;
  border-radius: 9999px;
  white-space: nowrap;
}

.ts-pill.yes {
  background: var(--t-hue-violet-bg);
  color: var(--t-hue-violet-fg);
  border: 1px solid var(--t-border-accent);
}

.ts-pill.no {
  background: var(--t-surface-2);
  color: var(--t-text-muted);
  border: 1px solid var(--t-border-strong);
}

.ts-effect {
  color: var(--t-text-muted);
  font-size: 0.8rem;
}

.ts-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--t-text-soft);
  font-size: 0.82rem;
  cursor: pointer;
  white-space: nowrap;
}

.ts-check.disabled {
  color: var(--t-text-subtle);
  cursor: default;
}
</style>
