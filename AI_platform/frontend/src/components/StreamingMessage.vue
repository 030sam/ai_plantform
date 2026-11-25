<script setup lang="ts">
import { Sparkles } from 'lucide-vue-next';
import { renderMarkdown } from '../utils/markdown';

defineProps<{
  text: string;
  modelName: string;
}>();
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
          <span class="pulse-dot"></span> 串流生成中
        </span>
      </div>

      <div class="message-body">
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
</style>
