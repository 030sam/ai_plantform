<script setup lang="ts">
import { computed } from 'vue';
import type { WebSearchStatus } from '../api/webSearch';

/**
 * 網頁搜尋說明列（第三階段模組 F，D-050）：輸入框上方，「搜尋：開」時顯示。
 * 寫明這則訊息的文字會送到 Tavily、本月已搜尋幾次；沒有 Tavily 金鑰時引導到「金鑰管理」。
 * D-053：「先讓模型整理搜尋關鍵字」勾選框（多一次模型呼叫）。
 */
const props = defineProps<{
  status: WebSearchStatus | null;
  keyId: number | null;
  rewrite: boolean;
  disabled?: boolean;
}>();

const emit = defineEmits<{
  (e: 'update:keyId', value: number | null): void;
  (e: 'update:rewrite', value: boolean): void;
}>();

function onRewriteChange(evt: Event) {
  emit('update:rewrite', (evt.target as HTMLInputElement).checked);
}

const keys = computed(() => props.status?.keys ?? []);

function onKeyChange(evt: Event) {
  const v = Number((evt.target as HTMLSelectElement).value);
  emit('update:keyId', Number.isInteger(v) && v > 0 ? v : null);
}
</script>

<template>
  <div class="web-search-panel" data-testid="web-search-panel">
    <template v-if="status && status.configured">
      <div class="web-search-note" data-testid="web-search-note">
        <template v-if="rewrite">這則訊息會先由右下角選的模型整理成一行搜尋關鍵字（補上前一輪提到的名稱、具體日期），再送到 Tavily 搜尋，</template>
        <template v-else>這則訊息的文字（前 {{ status.query_max_chars }} 字）會直接送到 Tavily 搜尋，</template>取前 {{ status.max_results }} 筆結果附在問題後面給模型，回答會附來源。送出後搜尋會自動關閉。
      </div>
      <label class="web-search-rewrite">
        <input
          type="checkbox"
          data-testid="web-search-rewrite"
          :checked="rewrite"
          :disabled="disabled"
          @change="onRewriteChange"
        />
        <span>先讓模型整理搜尋關鍵字（多一次模型呼叫；用 Gemini 會多佔一次額度）</span>
      </label>
      <div class="web-search-meta">
        <span data-testid="web-search-count">
          本月已搜尋 {{ status.month_count.toLocaleString() }} 次（本機計數；免費方案每月約 {{ status.free_monthly_credits.toLocaleString() }} 次，以 Tavily 網站為準）
        </span>
        <label v-if="keys.length > 1" class="web-search-key">
          <span>金鑰</span>
          <select data-testid="web-search-key" :value="keyId ?? ''" :disabled="disabled" @change="onKeyChange">
            <option v-for="k in keys" :key="k.id" :value="k.id">{{ k.alias }}（…{{ k.key_last4 }}）</option>
          </select>
        </label>
      </div>
    </template>
    <div v-else class="web-search-note warn" data-testid="web-search-note">
      還沒有 Tavily 金鑰：請到「金鑰管理」新增（供應商選「Tavily 網頁搜尋」），或關閉搜尋再送。
    </div>
  </div>
</template>

<style scoped>
.web-search-panel {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 8px 10px 0;
  font-size: 0.75rem;
  color: var(--t-text-subtle);
}

.web-search-note {
  line-height: 1.5;
}

.web-search-note.warn {
  color: var(--t-warn-fg);
}

.web-search-rewrite {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}

.web-search-rewrite input {
  margin: 0;
}

.web-search-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.web-search-key {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.web-search-key select {
  padding: 2px 6px;
  border-radius: 6px;
  border: 1px solid var(--t-border);
  background: var(--t-surface-2);
  color: inherit;
  font-family: inherit;
  font-size: 0.75rem;
}
</style>
