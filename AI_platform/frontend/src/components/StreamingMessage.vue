<script setup lang="ts">
import { renderMarkdown } from '../utils/markdown';

defineProps<{
  text: string;
  modelName: string;
}>();
</script>

<template>
  <div class="message-row assistant streaming">
    <div class="message-avatar">
      <span>🤖</span>
    </div>

    <div class="message-bubble">
      <div class="message-header">
        <span class="role-name">{{ modelName }}</span>
        <span class="status-tag streaming">串流生成中...</span>
      </div>

      <div class="message-body">
        <span v-html="renderMarkdown(text)"></span>
        <span class="cursor">▋</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.message-row {
  display: flex;
  gap: 12px;
  max-width: 85%;
  align-self: flex-start;
  margin-top: 8px;
}

.message-avatar {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  background-color: var(--color-bg-sidebar);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 1.1rem;
  flex-shrink: 0;
}

.message-bubble {
  background-color: var(--color-bg-surface);
  border: 1px solid var(--color-border);
  border-left: 4px solid var(--color-primary);
  border-radius: var(--radius-lg);
  padding: 12px 16px;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05);
}

.message-header {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.8rem;
  color: var(--color-text-muted);
  margin-bottom: 4px;
}

.role-name {
  font-weight: 600;
}

.status-tag.streaming {
  color: var(--color-primary);
  animation: pulse 1.5s infinite;
}

.cursor {
  color: var(--color-primary);
  animation: blink 1s infinite;
  margin-left: 2px;
}

@keyframes blink {
  0%, 100% { opacity: 1; }
  50% { opacity: 0; }
}

@keyframes pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.5; }
}
</style>
