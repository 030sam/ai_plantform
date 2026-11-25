<script setup lang="ts">
import { User, Sparkles, Square, TriangleAlert } from 'lucide-vue-next';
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
        <User v-if="msg.role === 'user'" :size="17" />
        <Sparkles v-else :size="17" />
      </div>

      <div class="message-bubble">
        <div class="message-header">
          <span class="role-name">{{ msg.role === 'user' ? '您' : (msg.model || 'AI 助手') }}</span>
          <span v-if="msg.status === 'aborted'" class="status-tag aborted"><Square :size="10" fill="currentColor" /> 已中止</span>
          <span v-if="msg.status === 'failed'" class="status-tag failed"><TriangleAlert :size="11" /> 生成失敗</span>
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
  gap: 28px;
  padding: 20px 0 8px;
}

.message-row {
  display: flex;
  gap: 14px;
  animation: fadeIn 0.3s cubic-bezier(0.16, 1, 0.3, 1);
}

@keyframes fadeIn {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: translateY(0); }
}

/* 使用者：靠右的淡色氣泡 */
.message-row.user {
  align-self: flex-end;
  flex-direction: row-reverse;
  max-width: 80%;
}

/* AI：滿版無氣泡，閱讀更舒適 */
.message-row.assistant,
.message-row.system {
  align-self: stretch;
}

.message-avatar {
  width: 34px;
  height: 34px;
  border-radius: 11px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  color: #bfdbfe;
  background: linear-gradient(135deg, rgba(59, 130, 246, 0.25), rgba(139, 92, 246, 0.25));
  border: 1px solid rgba(255, 255, 255, 0.12);
}

.message-row.user .message-avatar {
  color: #e2e8f0;
  background: #1e293b;
  border-color: rgba(255, 255, 255, 0.1);
}

.message-bubble {
  min-width: 0;
  color: #e2e8f0;
}

.message-row.user .message-bubble {
  background: linear-gradient(135deg, #2563eb, #1d4ed8);
  border: 1px solid rgba(255, 255, 255, 0.15);
  border-radius: 18px 18px 4px 18px;
  padding: 12px 18px;
  color: #ffffff;
  box-shadow: 0 8px 20px -6px rgba(37, 99, 235, 0.45);
}

.message-row.assistant .message-bubble,
.message-row.system .message-bubble {
  flex: 1;
  padding-top: 2px;
}

.message-row.aborted .message-bubble,
.message-row.failed .message-bubble {
  padding-left: 14px;
}

.message-row.aborted.assistant .message-bubble {
  border-left: 3px solid #f59e0b;
}

.message-row.failed.assistant .message-bubble {
  border-left: 3px solid #ef4444;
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

.message-row.assistant .role-name {
  color: #7dd3fc;
}

.status-tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 0.7rem;
  padding: 1px 8px;
  border-radius: 9999px;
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
  font-size: 0.97rem;
  line-height: 1.75;
  word-break: break-word;
}

.message-body :deep(p) {
  margin-bottom: 10px;
}

.message-body :deep(p:last-child) {
  margin-bottom: 0;
}

.message-body :deep(ul),
.message-body :deep(ol) {
  margin: 6px 0 10px;
  padding-left: 22px;
}

.message-body :deep(li) {
  margin-bottom: 4px;
}

.message-body :deep(a) {
  color: #60a5fa;
  text-underline-offset: 3px;
}

.message-body :deep(blockquote) {
  margin: 10px 0;
  padding: 2px 14px;
  border-left: 3px solid rgba(59, 130, 246, 0.5);
  color: #94a3b8;
}

.message-body :deep(pre) {
  background: #0b0f19;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 12px;
  padding: 14px 16px;
  overflow-x: auto;
  margin: 12px 0;
  font-family: var(--font-mono);
  font-size: 0.86rem;
  line-height: 1.6;
}

.message-body :deep(pre code) {
  background: transparent;
  padding: 0;
  color: #e2e8f0;
}

.message-body :deep(code) {
  font-family: var(--font-mono);
  background: rgba(255, 255, 255, 0.08);
  padding: 2px 6px;
  border-radius: 5px;
  font-size: 0.87em;
}

.message-row.user .message-body :deep(code) {
  background: rgba(0, 0, 0, 0.25);
}

/* 程式碼語法高亮配色 */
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

.message-footer {
  margin-top: 10px;
  font-size: 0.72rem;
  color: #64748b;
  display: flex;
  justify-content: flex-start;
}

.token-usage {
  background: rgba(255, 255, 255, 0.04);
  padding: 2px 10px;
  border-radius: 9999px;
  border: 1px solid rgba(255, 255, 255, 0.06);
  color: #93c5fd;
}

.estimate-badge {
  color: #f59e0b;
  margin-left: 4px;
}
</style>
