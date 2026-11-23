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
        <span class="status-tag streaming">
          <span class="pulse-dot"></span> 串流生成中
        </span>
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
  gap: 14px;
  max-width: 82%;
  align-self: flex-start;
  margin-top: 8px;
  animation: fadeIn 0.25s ease-out;
}

@keyframes fadeIn {
  from { opacity: 0; transform: translateY(6px); }
  to { opacity: 1; transform: translateY(0); }
}

.message-avatar {
  width: 38px;
  height: 38px;
  border-radius: 12px;
  background: #1e293b;
  border: 1px solid rgba(255, 255, 255, 0.1);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 1.15rem;
  flex-shrink: 0;
  box-shadow: 0 4px 10px rgba(0, 0, 0, 0.25);
}

.message-bubble {
  background: #1e293b;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-left: 4px solid #3b82f6;
  border-radius: 18px 18px 18px 4px;
  padding: 14px 18px;
  box-shadow: 0 8px 24px -4px rgba(0, 0, 0, 0.3);
  color: #f1f5f9;
}

.message-header {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.76rem;
  color: #94a3b8;
  margin-bottom: 6px;
}

.role-name {
  font-weight: 600;
  color: #38bdf8;
}

.status-tag.streaming {
  color: #38bdf8;
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 0.7rem;
}

.pulse-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #38bdf8;
  box-shadow: 0 0 8px #38bdf8;
  animation: pulse 1.2s infinite;
}

.cursor {
  color: #38bdf8;
  animation: blink 0.9s infinite;
  margin-left: 2px;
  font-size: 1.1em;
}

.message-body {
  font-size: 0.95rem;
  line-height: 1.65;
  word-break: break-word;
}

@keyframes blink {
  0%, 100% { opacity: 1; }
  50% { opacity: 0; }
}

@keyframes pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.4; transform: scale(0.85); }
}
</style>
