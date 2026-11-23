<script setup lang="ts">
import { renderMarkdown } from '../utils/markdown';

export interface ChatMessage {
  id: number;
  conversation_id: number;
  role: 'user' | 'assistant' | 'system';
  status: 'completed' | 'aborted' | 'failed';
  content_blocks: Array<{ type: string; text: string }>;
  api_key_id?: number;
  model?: string;
  usage?: { input_tokens: number; output_tokens: number; is_estimated: boolean };
  created_at: string;
}

defineProps<{
  messages: ChatMessage[];
}>();

function getMessageText(msg: ChatMessage): string {
  if (!msg.content_blocks || msg.content_blocks.length === 0) return '';
  return msg.content_blocks.map(b => b.text).join('\n');
}
</script>

<template>
  <div class="message-history">
    <div
      v-for="msg in messages"
      :key="msg.id"
      :class="['message-row', msg.role, msg.status]"
    >
      <div class="message-avatar">
        <span v-if="msg.role === 'user'">👤</span>
        <span v-else>🤖</span>
      </div>

      <div class="message-bubble">
        <div class="message-header">
          <span class="role-name">{{ msg.role === 'user' ? '您' : (msg.model || 'AI 助手') }}</span>
          <span v-if="msg.status === 'aborted'" class="status-tag aborted">⏹ 已中止</span>
          <span v-if="msg.status === 'failed'" class="status-tag failed">⚠️ 生成失敗</span>
        </div>

        <div class="message-body" v-html="renderMarkdown(getMessageText(msg))"></div>

        <div v-if="msg.usage && msg.role === 'assistant'" class="message-footer">
          <span class="token-usage">
            Tokens: {{ msg.usage.is_estimated ? '~' : '' }}{{ msg.usage.input_tokens + msg.usage.output_tokens }}
            <span v-if="msg.usage.is_estimated" class="estimate-badge">(預估)</span>
          </span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.message-history {
  display: flex;
  flex-direction: column;
  gap: 20px;
  padding: 16px 0;
}

.message-row {
  display: flex;
  gap: 14px;
  max-width: 82%;
  animation: fadeIn 0.25s ease-out;
}

@keyframes fadeIn {
  from { opacity: 0; transform: translateY(6px); }
  to { opacity: 1; transform: translateY(0); }
}

.message-row.user {
  align-self: flex-end;
  flex-direction: row-reverse;
}

.message-row.assistant {
  align-self: flex-start;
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

.message-row.user .message-avatar {
  background: linear-gradient(135deg, #1e3a8a, #2563eb);
}

.message-bubble {
  background: #1e293b;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 18px 18px 18px 4px;
  padding: 14px 18px;
  box-shadow: 0 8px 24px -4px rgba(0, 0, 0, 0.3);
  color: #f1f5f9;
}

.message-row.user .message-bubble {
  background: linear-gradient(135deg, #2563eb, #1d4ed8);
  border: 1px solid rgba(255, 255, 255, 0.15);
  border-radius: 18px 18px 4px 18px;
  color: #ffffff;
  box-shadow: 0 8px 20px -4px rgba(37, 99, 235, 0.4);
}

.message-row.aborted .message-bubble {
  border-left: 4px solid #f59e0b;
}

.message-row.failed .message-bubble {
  border-left: 4px solid #ef4444;
}

.message-header {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.76rem;
  color: #94a3b8;
  margin-bottom: 6px;
}

.message-row.user .message-header {
  color: rgba(255, 255, 255, 0.75);
  justify-content: flex-end;
}

.role-name {
  font-weight: 600;
}

.status-tag {
  font-size: 0.7rem;
  padding: 1px 6px;
  border-radius: 4px;
}

.status-tag.aborted {
  background: rgba(245, 158, 11, 0.15);
  color: #fbbf24;
}

.status-tag.failed {
  background: rgba(239, 68, 68, 0.15);
  color: #f87171;
}

.message-body {
  font-size: 0.95rem;
  line-height: 1.65;
  word-break: break-word;
}

.message-body :deep(p) {
  margin-bottom: 8px;
}

.message-body :deep(p:last-child) {
  margin-bottom: 0;
}

.message-body :deep(pre) {
  background: #0b0f19;
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: 10px;
  padding: 12px 14px;
  overflow-x: auto;
  margin: 10px 0;
  font-family: var(--font-mono);
  font-size: 0.88rem;
}

.message-body :deep(code) {
  font-family: var(--font-mono);
  background: rgba(0, 0, 0, 0.3);
  padding: 2px 5px;
  border-radius: 4px;
  font-size: 0.88em;
}

.message-footer {
  margin-top: 10px;
  font-size: 0.72rem;
  color: #64748b;
  display: flex;
  justify-content: flex-end;
}

.token-usage {
  background: rgba(15, 23, 42, 0.6);
  padding: 2px 8px;
  border-radius: 6px;
  border: 1px solid rgba(255, 255, 255, 0.05);
  color: #93c5fd;
}

.estimate-badge {
  color: #f59e0b;
  margin-left: 4px;
}
</style>
