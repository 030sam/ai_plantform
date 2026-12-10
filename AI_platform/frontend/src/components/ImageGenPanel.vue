<script setup lang="ts">
import { Loader2 } from 'lucide-vue-next';
import { IMAGE_GEN_SIZES } from '../api/imageGeneration';
import type { ImageGenSettings } from '../composables/useImageGeneration';

/**
 * 生圖設定（第三階段模組 E，D-049）：輸入框上方的小面板。
 * 只接自架 OpenAI 相容生圖伺服器；面板寫明哪些可以用、哪些不行（D-045 第 6 點）。
 */
const props = defineProps<{
  modelValue: ImageGenSettings;
  running?: boolean;
  disabled?: boolean;
}>();

const emit = defineEmits<{
  (e: 'update:modelValue', value: ImageGenSettings): void;
}>();

function update<K extends keyof ImageGenSettings>(key: K, value: ImageGenSettings[K]) {
  emit('update:modelValue', { ...props.modelValue, [key]: value });
}

function onInput(key: 'model' | 'baseUrl', evt: Event) {
  update(key, (evt.target as HTMLInputElement).value);
}

function onSize(evt: Event) {
  update('size', (evt.target as HTMLSelectElement).value);
}
</script>

<template>
  <div class="image-gen-panel" data-testid="image-gen-panel">
    <div class="image-gen-fields">
      <label class="image-gen-field">
        <span>生圖網址</span>
        <input
          type="text"
          data-testid="image-gen-base-url"
          placeholder="例如 http://127.0.0.1:7860/v1"
          :value="modelValue.baseUrl"
          :disabled="disabled || running"
          @input="onInput('baseUrl', $event)"
        />
      </label>
      <label class="image-gen-field">
        <span>模型名稱</span>
        <input
          type="text"
          data-testid="image-gen-model"
          placeholder="例如 sd-turbo"
          :value="modelValue.model"
          :disabled="disabled || running"
          @input="onInput('model', $event)"
        />
      </label>
      <label class="image-gen-field size">
        <span>尺寸</span>
        <select data-testid="image-gen-size" :value="modelValue.size" :disabled="disabled || running" @change="onSize">
          <option v-for="s in IMAGE_GEN_SIZES" :key="s" :value="s">{{ s }}</option>
        </select>
      </label>
    </div>

    <ul class="image-gen-support" data-testid="image-gen-support">
      <li class="ok">
        可以用：自架的 OpenAI 相容生圖伺服器（<code>/v1/images/generations</code>，例如 stable-diffusion.cpp 的 sd-server、LocalAI）
      </li>
      <li class="no">不能用：LM Studio（gemma-4-E2B-it 只能看圖）、Gemini、Claude（Google 生圖 API 沒有免費額度，要開計費，目前沒有接）</li>
      <li class="info" data-testid="image-gen-any-model">
        生圖只用上面填的生圖網址，跟右下角選的對話模型無關；不論對話用 Gemini、Claude 或自架模型都可以生圖。
      </li>
    </ul>

    <div class="image-gen-note" data-testid="image-gen-note">
      <template v-if="running">
        <Loader2 :size="13" class="spin-icon" /> 正在生成圖片…本機生圖可能要幾十秒到幾分鐘
      </template>
      <template v-else-if="!modelValue.baseUrl.trim() || !modelValue.model.trim()">
        請先填生圖網址與模型名稱。
      </template>
      <template v-else>本機生成，不計費。在下面輸入想要的圖片內容，按發送開始生成。</template>
    </div>
  </div>
</template>

<style scoped>
.image-gen-panel {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px 10px 0;
  font-size: 0.78rem;
  color: var(--t-text-muted);
}

.image-gen-fields {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.image-gen-field {
  display: flex;
  flex-direction: column;
  gap: 2px;
  flex: 1 1 180px;
  min-width: 0;
}

.image-gen-field.size {
  flex: 0 0 120px;
}

.image-gen-field span {
  font-size: 0.72rem;
  color: var(--t-text-subtle);
}

.image-gen-field input,
.image-gen-field select {
  width: 100%;
  padding: 5px 8px;
  border-radius: 8px;
  border: 1px solid var(--t-border);
  background: var(--t-surface-2);
  color: inherit;
  font-family: inherit;
  font-size: 0.8rem;
}

.image-gen-support {
  margin: 0;
  padding-left: 18px;
  font-size: 0.72rem;
  line-height: 1.5;
}

.image-gen-support li.ok {
  color: var(--t-text-muted);
}

.image-gen-support li.no {
  color: var(--t-text-subtle);
}

.image-gen-support li.info {
  color: var(--t-text-muted);
}

.image-gen-support code {
  font-size: 0.7rem;
}

.image-gen-note {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 0.75rem;
  color: var(--t-text-subtle);
}

.spin-icon {
  animation: image-gen-spin 1s linear infinite;
}

@keyframes image-gen-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
