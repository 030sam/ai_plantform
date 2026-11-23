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
          <span class="role-name">{{ msg.role === 'user' ? '你' : (msg.model || 'AI 助手') }}</span>
          <span v-if="msg.status === 'aborted'" class="status-tag aborted">[已中止]</span>
          <span v-if="msg.status === 'failed'" class="status-tag failed">[生成失敗]</span>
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
  gap: 16px;
  padding: 16px 0;
}

.message-row {
  display: flex;
  gap: 12px;
  max-width: 85%;
}

.message-row.user {
  align-self: flex-end;
  flex-direction: row-reverse;
}

.message-row.assistant {
  align-self: flex-start;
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
  border-radius: var(--radius-lg);
  padding: 12px 16px;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05);
}

.message-row.user .message-bubble {
  background-color: var(--color-primary-subtle);
  border-color: var(--color-primary);
}

.message-row.aborted .message-bubble {
  border-left: 4px solid var(--color-warning);
}

.message-row.failed .message-bubble {
  border-left: 4px solid var(--color-error);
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

.status-tag.aborted {
  color: var(--color-warning);
  font-weight: 500;
}

.status-tag.failed {
  color: var(--color-error);
  font-weight: 500;
}

.message-body {
  font-size: 0.95rem;
  line-height: 1.6;
  word-break: break-word;
}

.message-footer {
  margin-top: 8px;
  font-size: 0.75rem;
  color: var(--color-text-subtle);
  display: flex;
  justify-content: flex-end;
}

.estimate-badge {
  color: var(--color-warning);
  margin-left: 4px;
}
</style>
