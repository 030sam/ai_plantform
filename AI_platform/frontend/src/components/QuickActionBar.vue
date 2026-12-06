<script setup lang="ts">
import { Loader2, RefreshCw, RotateCcw } from 'lucide-vue-next';
import RerunModelMenu from './RerunModelMenu.vue';
import type { QuickReplyItem } from '../api/quickReplies';
import type { RunKeyItem } from '../utils/runTarget';

/**
 * 快捷欄（D-047 模型建議的下一步＋D-048「換模型再跑」）。
 * D-051：從 ChatView 抽出成元件，固定放在最新回答的下方；「重新生成」（D-048）也放在這裡。
 */
defineProps<{
  canRerun: boolean;
  /** 可以重新生成最新回答（後續用的那份）；regenerateModel 是那份回答的模型 */
  canRegenerate: boolean;
  regenerateModel: string;
  showRerunMenu: boolean;
  currentModel: string;
  currentBaseUrl: string;
  keys: RunKeyItem[];
  answerCount: number;
  maxAnswers: number;
  rerunError: string;
  showQuickReplies: boolean;
  loading: boolean;
  error: string;
  items: QuickReplyItem[];
}>();

const emit = defineEmits<{
  (e: 'toggle-rerun'): void;
  (e: 'regenerate'): void;
  (e: 'rerun-confirm', model: string, baseUrl: string): void;
  (e: 'rerun-cancel'): void;
  (e: 'pick', item: QuickReplyItem): void;
}>();
</script>

<template>
  <div class="quick-action-area" data-testid="quick-action-area">
    <!-- D-048：換模型再跑一次的選單 -->
    <RerunModelMenu
      v-if="showRerunMenu && canRerun"
      :current-model="currentModel"
      :current-base-url="currentBaseUrl"
      :keys="keys"
      :answer-count="answerCount"
      :max-answers="maxAnswers"
      :error="rerunError"
      @confirm="(model: string, baseUrl: string) => emit('rerun-confirm', model, baseUrl)"
      @cancel="emit('rerun-cancel')"
    />
    <!-- 快捷欄：D-048「重新生成」「換模型再跑」在最前面（沒有建議時也顯示），後面是 D-047 模型建議的下一步 -->
    <div v-if="canRerun || canRegenerate || showQuickReplies" class="quick-action-bar" data-testid="quick-action-bar">
      <button
        v-if="canRegenerate"
        type="button"
        class="quick-reply-btn rerun-btn"
        data-testid="regenerate-btn"
        :title="`用 ${regenerateModel || '同一個模型'} 重新回答，取代這一份（舊的從畫面移除、資料庫保留）`"
        @click="emit('regenerate')"
      >
        <RotateCcw :size="12" /> 重新生成
      </button>
      <button
        v-if="canRerun"
        type="button"
        :class="['quick-reply-btn', 'rerun-btn', { active: showRerunMenu }]"
        data-testid="rerun-open-btn"
        title="用另一個（或同一個）模型再回答一次這個問題，結果並排顯示"
        @click="emit('toggle-rerun')"
      >
        <RefreshCw :size="12" /> 換模型再跑
      </button>
      <!-- D-047：模型建議的下一步；點按鈕會把內容放進輸入框，可修改後再送出 -->
      <div v-if="showQuickReplies" class="quick-reply-bar" data-testid="quick-reply-bar">
        <span v-if="loading" class="quick-reply-state" data-testid="quick-reply-loading">
          <Loader2 :size="13" class="spin-icon" /> 正在想下一步…
        </span>
        <span v-else-if="error" class="quick-reply-state error" data-testid="quick-reply-error">
          沒有產生建議：{{ error }}
        </span>
        <template v-else>
          <button
            v-for="item in items"
            :key="item.label"
            type="button"
            class="quick-reply-btn"
            data-testid="quick-reply-btn"
            :title="item.prompt"
            @click="emit('pick', item)"
          >
            {{ item.label }}
          </button>
        </template>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 放在最新回答下方，對齊回答氣泡（略過頭像寬度） */
.quick-action-area {
  margin: -8px 0 12px 48px;
}

.quick-action-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-bottom: 8px;
}

.quick-reply-bar {
  display: contents;
}

.quick-reply-btn {
  max-width: 100%;
  padding: 5px 12px;
  border-radius: var(--radius-full);
  border: 1px solid var(--t-border-strong);
  background: var(--t-surface-2);
  color: var(--t-text);
  font-family: inherit;
  font-size: 0.82rem;
  cursor: pointer;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  transition: border-color 0.15s, background-color 0.15s;
}

.quick-reply-btn:hover {
  border-color: var(--t-border-accent);
}

.quick-reply-btn.rerun-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border-style: dashed;
}

.quick-reply-btn.rerun-btn.active {
  border-color: var(--t-border-accent);
  background: var(--t-primary-soft);
}

.quick-reply-state {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 0.78rem;
  color: var(--t-text-subtle);
}

.quick-reply-state.error {
  color: var(--t-text-muted);
}

.spin-icon {
  animation: quick-spin 1s linear infinite;
}

@keyframes quick-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
