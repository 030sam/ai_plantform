<script setup lang="ts">
import { ref, computed } from 'vue';
import { RefreshCw, X } from 'lucide-vue-next';
import { ALL_MODELS } from '../utils/modelCatalog';
import { cloudProviderOf, type RunKeyItem } from '../utils/runTarget';

/**
 * D-048：「換模型再跑」選單（從快捷欄開啟）
 * - 可以選同一個模型再跑一次、其他雲端模型，或自架 API（LM Studio 等）
 * - 只影響這一次重跑，不改右下角目前選的模型
 */
const props = defineProps<{
  currentModel: string;
  currentBaseUrl: string;
  keys: RunKeyItem[];
  answerCount: number;
  maxAnswers: number;
  error?: string;
}>();

const emit = defineEmits<{
  (e: 'confirm', model: string, baseUrl: string): void;
  (e: 'cancel'): void;
}>();

type Mode = 'same' | 'cloud' | 'custom';
const mode = ref<Mode>('same');

const hasKey = (provider: 'gemini' | 'anthropic') =>
  props.keys.some((k) => k.provider.toLowerCase() === provider && !(k.base_url || '').trim());

const providerGroups = computed(() =>
  (['gemini', 'anthropic'] as const).map((p) => ({
    provider: p,
    label: p === 'gemini' ? 'Gemini' : 'Claude（Anthropic）',
    available: hasKey(p),
    models: ALL_MODELS[p],
  }))
);

function defaultCloudModel(): string {
  const all = providerGroups.value.filter((g) => g.available).flatMap((g) => g.models.map((m) => m.id));
  return all.find((id) => id !== props.currentModel) ?? all[0] ?? '';
}
const cloudModel = ref(defaultCloudModel());
const customModel = ref(props.currentBaseUrl ? props.currentModel : '');
const customUrl = ref(props.currentBaseUrl);

const sameLabel = computed(() =>
  props.currentBaseUrl ? `${props.currentModel}（自架 API）` : props.currentModel
);

const isFull = computed(() => props.answerCount >= props.maxAnswers);

const localError = computed(() => {
  if (isFull.value) return `這個問題已有 ${props.answerCount} 份回答（最多 ${props.maxAnswers} 份），請用回答上的「重新生成」取代其中一份。`;
  if (mode.value === 'cloud') {
    if (!cloudModel.value) return '請選擇模型（需要先在金鑰管理新增 Gemini 或 Anthropic 的 API Key）';
  }
  if (mode.value === 'custom') {
    if (!customModel.value.trim()) return '請輸入自架模型名稱';
    if (!customUrl.value.trim()) return '請輸入自架 API 位置，例如 http://127.0.0.1:1234/v1';
  }
  return '';
});

function confirm() {
  if (localError.value) return;
  if (mode.value === 'same') {
    emit('confirm', props.currentModel, props.currentBaseUrl);
  } else if (mode.value === 'cloud') {
    emit('confirm', cloudModel.value, '');
  } else {
    emit('confirm', customModel.value.trim(), customUrl.value.trim());
  }
}

function providerHint(model: string): string {
  return cloudProviderOf(model) === 'gemini' ? 'Gemini' : 'Claude';
}
</script>

<template>
  <div class="rerun-menu" role="dialog" aria-label="換模型再跑一次" data-testid="rerun-menu">
    <div class="rerun-menu-head">
      <strong><RefreshCw :size="14" /> 換模型再跑一次</strong>
      <button type="button" class="rerun-close" aria-label="關閉" @click="emit('cancel')"><X :size="14" /></button>
    </div>
    <p class="rerun-note">
      用選的模型重新回答同一個問題，結果會和原本的回答並排顯示。會再呼叫一次模型，雲端模型會多用一次額度。
      目前這個問題有 {{ answerCount }} 份回答（最多 {{ maxAnswers }} 份）。
    </p>

    <label class="rerun-option">
      <input v-model="mode" type="radio" value="same" data-testid="rerun-mode-same" />
      <span>同一個模型再跑一次：<b>{{ sameLabel }}</b></span>
    </label>

    <label class="rerun-option">
      <input v-model="mode" type="radio" value="cloud" data-testid="rerun-mode-cloud" />
      <span>換成雲端模型</span>
    </label>
    <select
      v-if="mode === 'cloud'"
      v-model="cloudModel"
      class="rerun-select"
      data-testid="rerun-cloud-select"
    >
      <optgroup v-for="g in providerGroups" :key="g.provider" :label="g.available ? g.label : `${g.label}（沒有 API Key）`">
        <option v-for="m in g.models" :key="m.id" :value="m.id" :disabled="!g.available">
          {{ m.id }}{{ m.id === currentModel ? '（目前）' : '' }}
        </option>
      </optgroup>
    </select>

    <label class="rerun-option">
      <input v-model="mode" type="radio" value="custom" data-testid="rerun-mode-custom" />
      <span>換成自架 API（例如 LM Studio）</span>
    </label>
    <div v-if="mode === 'custom'" class="rerun-custom">
      <input v-model="customModel" class="rerun-input" placeholder="模型名稱，例如 google/gemma-4-e2b" data-testid="rerun-custom-model" />
      <input v-model="customUrl" class="rerun-input" placeholder="API 位置，例如 http://127.0.0.1:1234/v1" data-testid="rerun-custom-url" />
    </div>

    <p v-if="localError || error" class="rerun-error" data-testid="rerun-error">{{ localError || error }}</p>
    <p v-else-if="mode === 'cloud' && cloudModel" class="rerun-hint">將使用 {{ providerHint(cloudModel) }} 的 API Key</p>

    <div class="rerun-actions">
      <button type="button" class="rerun-cancel" @click="emit('cancel')">取消</button>
      <button type="button" class="rerun-start" data-testid="rerun-start" :disabled="!!localError" @click="confirm">開始重跑</button>
    </div>
  </div>
</template>

<style scoped>
.rerun-menu {
  max-width: 960px;
  margin: 0 auto 8px;
  padding: 12px 14px;
  border: 1px solid var(--t-border-strong);
  border-radius: 12px;
  background: var(--t-surface);
  box-shadow: var(--t-shadow-pop);
  color: var(--t-text);
  font-size: 0.85rem;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.rerun-menu-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.rerun-menu-head strong {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.rerun-close {
  border: none;
  background: transparent;
  color: var(--t-text-muted);
  cursor: pointer;
}
.rerun-note,
.rerun-hint {
  margin: 0;
  color: var(--t-text-subtle);
  font-size: 0.78rem;
}
.rerun-option {
  display: flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}
.rerun-select,
.rerun-input {
  width: 100%;
  padding: 6px 8px;
  border: 1px solid var(--t-border-strong);
  border-radius: 8px;
  background: var(--t-bg);
  color: var(--t-text);
  font-family: inherit;
  font-size: 0.82rem;
  box-sizing: border-box;
}
.rerun-custom {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.rerun-error {
  margin: 0;
  color: var(--t-warn-fg);
  font-size: 0.78rem;
}
.rerun-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
.rerun-cancel,
.rerun-start {
  padding: 5px 14px;
  border-radius: var(--radius-full);
  border: 1px solid var(--t-border-strong);
  background: var(--t-surface-2);
  color: var(--t-text);
  font-family: inherit;
  cursor: pointer;
}
.rerun-start {
  background: var(--t-primary);
  border-color: var(--t-primary);
  color: var(--t-on-primary);
}
.rerun-start:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
