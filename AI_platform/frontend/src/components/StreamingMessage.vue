<script setup lang="ts">
import { computed } from 'vue';
import { Sparkles, Check } from 'lucide-vue-next';
import { renderMarkdown } from '../utils/markdown';
import ReasoningPanel from './ReasoningPanel.vue';

export interface PdfStreamingProgress {
  strategy?: 'map_reduce' | 'map_only' | 'direct' | string | null;
  actionId?: string | null;
  actionLabel?: string | null;
  phase?: 'map' | 'reduce' | 'direct' | string | null;
  index?: number;
  total?: number;
  status?: 'start' | 'done' | string;
  pages?: string | null;
  message?: string | null;
  completedMapCount?: number;
  chunkCount?: number;
}

const props = defineProps<{
  text: string;
  modelName: string;
  pdfProgress?: PdfStreamingProgress | null;
  /** D-052：模型的思考過程（還沒開始寫答案時展開，開始寫答案後自動收起） */
  reasoning?: string;
}>();

const isThinking = computed(() => Boolean(props.reasoning && props.reasoning.trim() && !props.text));

const isPdfMode = computed(() => Boolean(props.pdfProgress));

const badgeLabel = computed(() => {
  const p = props.pdfProgress;
  if (!p) return isThinking.value ? '思考中' : '串流生成中';
  if (p.strategy === 'map_only') return '逐塊翻譯串流中';
  if (p.phase === 'map') return 'Map 分析中';
  if (p.phase === 'reduce' && !props.text) return 'Reduce 整合中';
  return '串流生成中';
});

const progressPercent = computed(() => {
  const p = props.pdfProgress;
  if (!p) return 0;
  if (p.strategy === 'direct' || p.phase === 'direct') {
    return props.text ? 80 : 35;
  }
  const total = p.total || p.chunkCount || 0;
  if (total <= 0) return 0;
  if (p.phase === 'reduce') {
    const idx = p.index || 1;
    const base = 85;
    const extra = Math.min(14, Math.round((idx / total) * 14));
    return base + extra;
  }
  const completed = p.completedMapCount ?? (p.status === 'done' ? p.index || 0 : Math.max(0, (p.index || 1) - 1));
  return Math.min(100, Math.round((completed / total) * 100));
});

const showBody = computed(() => {
  if (!props.pdfProgress) return true;
  if (props.text) return true;
  return props.pdfProgress.strategy === 'direct' || props.pdfProgress.phase === 'direct';
});
</script>

<template>
  <div class="message-row assistant streaming">
    <div class="message-avatar">
      <Sparkles :size="17" />
    </div>

    <div class="message-bubble">
      <div class="message-header">
        <span class="role-name">{{ modelName }}</span>
        <span class="status-tag streaming">
          <span class="pulse-dot"></span> {{ badgeLabel }}
        </span>
      </div>

      <!-- PDF Map-Reduce / Map-only / Direct 執行進度面板 -->
      <div v-if="isPdfMode && pdfProgress" class="pdf-progress-box">
        <template v-if="pdfProgress.strategy === 'map_only'">
          <div class="progress-title">
            翻譯進度：第 {{ pdfProgress.index || 1 }} / {{ pdfProgress.total || pdfProgress.chunkCount || 1 }} 塊{{ pdfProgress.status === 'done' ? '完成' : '處理中' }}<span v-if="pdfProgress.pages">（第 {{ pdfProgress.pages }} 頁）</span>
            <span class="progress-sub">｜ 無 Reduce 階段</span>
          </div>
          <div class="progress-track">
            <div class="progress-fill" :style="{ width: progressPercent + '%' }"></div>
          </div>
        </template>

        <template v-else-if="pdfProgress.phase === 'map'">
          <div class="progress-title">
            正在分析文件片段：第 {{ pdfProgress.index || 1 }} / {{ pdfProgress.total || pdfProgress.chunkCount || 1 }} 塊<span v-if="pdfProgress.pages">（第 {{ pdfProgress.pages }} 頁）</span>
          </div>
          <div class="progress-bar-row">
            <div class="progress-track">
              <div class="progress-fill" :style="{ width: progressPercent + '%' }"></div>
            </div>
            <span class="progress-pct">
              {{ progressPercent }}%（已完成 {{ pdfProgress.completedMapCount ?? 0 }} / {{ pdfProgress.total || pdfProgress.chunkCount || 1 }} 塊）
            </span>
          </div>
          <p class="progress-hint">
            為保持版面清晰，各塊中間摘要不會即時顯示於此，完成後將保存於訊息紀錄供查閱。
          </p>
        </template>

        <template v-else-if="pdfProgress.phase === 'reduce'">
          <div v-if="text" class="reduce-done-summary">
            <span><Check :size="13" /> Map {{ pdfProgress.chunkCount || pdfProgress.total || 1 }} 塊完成</span>
            <span>｜</span>
            <span><Check :size="13" /> Reduce 整合輸出中</span>
          </div>
          <template v-else>
            <div class="progress-title">
              <template v-if="(pdfProgress.total || 1) > 1">
                Reduce 階段：第 {{ pdfProgress.index || 1 }} / {{ pdfProgress.total }} 組群摘要整合中…
              </template>
              <template v-else>
                Reduce 階段：正在彙整 {{ pdfProgress.chunkCount || pdfProgress.total || 1 }} 份片段摘要並產生最終結果… (第 {{ pdfProgress.index || 1 }} / {{ pdfProgress.total || 1 }} 輪整合)
              </template>
            </div>
            <div class="progress-bar-row">
              <div class="progress-track">
                <div class="progress-fill" :style="{ width: progressPercent + '%' }"></div>
              </div>
              <span class="progress-pct">{{ progressPercent }}%</span>
            </div>
          </template>
        </template>

        <template v-else>
          <div class="progress-title">
            單次分析（Direct 模式）<span v-if="pdfProgress.actionLabel"> — {{ pdfProgress.actionLabel }}</span>
          </div>
        </template>
      </div>

      <ReasoningPanel v-if="reasoning" :text="reasoning" :active="isThinking" />

      <div v-if="showBody && !isThinking" class="message-body" :class="{ 'has-pdf-divider': isPdfMode }">
        <span v-html="renderMarkdown(text)"></span>
        <span class="cursor"></span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.message-row {
  display: flex;
  gap: 14px;
  max-width: 82%;
  align-self: flex-start;
  margin-top: 8px;
  animation: fadeIn 0.3s cubic-bezier(0.16, 1, 0.3, 1);
}

@keyframes fadeIn {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: translateY(0); }
}

.message-avatar {
  width: 36px;
  height: 36px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  color: var(--t-avatar-fg);
  background: var(--t-avatar-bg);
  border: 1px solid var(--t-avatar-border);
  box-shadow: 0 0 20px -2px var(--t-stream);
}

.message-bubble {
  min-width: 0;
  background: var(--t-surface);
  border: 1px solid var(--t-border);
  border-left: 4px solid var(--t-stream);
  border-radius: 18px 18px 18px 4px;
  padding: 14px 18px;
  box-shadow: var(--t-shadow-card);
  color: var(--t-text);
}

.message-header {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.76rem;
  color: var(--t-text-subtle);
  margin-bottom: 6px;
}

.role-name {
  font-family: var(--font-mono);
  font-size: 0.74rem;
  font-weight: 600;
  color: var(--t-primary-text);
}

.status-tag.streaming {
  color: var(--t-stream);
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 0.7rem;
  padding: 1px 9px;
  border-radius: 9999px;
  background: var(--t-stream-bg);
}

.pulse-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--t-stream);
  box-shadow: 0 0 8px var(--t-stream);
  animation: pulse 1.2s infinite;
}

.message-body {
  font-size: 0.97rem;
  line-height: 1.75;
  word-break: break-word;
}

.message-body :deep(p) {
  margin-bottom: 10px;
}

.message-body :deep(ul),
.message-body :deep(ol) {
  margin: 6px 0 10px;
  padding-left: 22px;
}

.message-body :deep(a) {
  color: var(--t-link);
}

.message-body :deep(pre) {
  background: var(--t-code-bg);
  border: 1px solid var(--t-code-border);
  border-radius: 14px;
  padding: 14px 16px;
  overflow-x: auto;
  margin: 12px 0;
  font-family: var(--font-mono);
  font-size: 0.86rem;
  line-height: 1.6;
  box-shadow: var(--t-shadow-card);
}

.message-body :deep(pre code) {
  background: transparent;
  color: var(--t-code-fg);
  padding: 0;
}

.message-body :deep(code) {
  font-family: var(--font-mono);
  background: var(--t-inline-code-bg);
  color: var(--t-inline-code-fg);
  padding: 2px 6px;
  border-radius: 6px;
  font-size: 0.87em;
}

.message-body :deep(.hljs-keyword),
.message-body :deep(.hljs-selector-tag),
.message-body :deep(.hljs-built_in) { color: #c4b5fd; }
.message-body :deep(.hljs-string),
.message-body :deep(.hljs-attr) { color: #86efac; }
.message-body :deep(.hljs-number),
.message-body :deep(.hljs-literal) { color: #fdba74; }
.message-body :deep(.hljs-title),
.message-body :deep(.hljs-function) { color: #7dd3fc; }
.message-body :deep(.hljs-comment) { color: #64748b; font-style: italic; }

.cursor {
  display: inline-block;
  width: 8px;
  height: 1.05em;
  margin-left: 3px;
  vertical-align: text-bottom;
  border-radius: 2px;
  background: var(--t-stream);
  box-shadow: 0 0 10px var(--t-stream);
  animation: blink 0.9s infinite;
}

@keyframes blink {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.15; }
}

@keyframes pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.4; transform: scale(0.85); }
}

.pdf-progress-box {
  margin: 6px 0 8px;
  padding: 10px 12px;
  border-radius: 12px;
  background: var(--t-surface-2);
  border: 1px solid var(--t-border);
  font-size: 0.84rem;
  color: var(--t-text);
}

.progress-title {
  font-weight: 600;
  margin-bottom: 6px;
}

.progress-sub {
  font-weight: 400;
  color: var(--t-text-muted);
}

.progress-bar-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.progress-track {
  flex: 1;
  height: 7px;
  border-radius: 9999px;
  background: var(--t-seg-bg);
  overflow: hidden;
}

.progress-fill {
  height: 100%;
  border-radius: 9999px;
  background: var(--t-stream);
  transition: width 0.25s ease;
}

.progress-pct {
  font-family: var(--font-mono);
  font-size: 0.74rem;
  color: var(--t-text-muted);
  white-space: nowrap;
}

.progress-hint {
  margin-top: 6px;
  font-size: 0.76rem;
  color: var(--t-text-muted);
}

.reduce-done-summary {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.8rem;
  color: var(--t-ok-fg);
}

.reduce-done-summary span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.message-body.has-pdf-divider {
  margin-top: 8px;
  padding-top: 10px;
  border-top: 1px solid var(--t-border);
}
</style>
