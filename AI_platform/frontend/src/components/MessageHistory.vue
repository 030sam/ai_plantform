<script setup lang="ts">
import { User, Sparkles, Square, TriangleAlert, FileText, OctagonAlert } from 'lucide-vue-next';
import { renderMarkdown } from '../utils/markdown';
import { attachmentContentUrl, formatMissingField, type StructuredErrorPayload } from '../api/attachments';

export interface MessageContentBlock {
  type: string;
  text?: string;
  attachment_id?: number;
  mime_type?: string;
  filename?: string;
  page_count?: number;
  [key: string]: any;
}

export interface MessagePdfProgressMeta {
  phase?: string | null;
  index?: number | null;
  total?: number | null;
  completed_chunks?: number | null;
  chunk_count?: number | null;
  strategy?: string | null;
}

export interface ChatMessage {
  id: number;
  conversation_id: number;
  role: 'user' | 'assistant' | 'system';
  status: 'completed' | 'aborted' | 'failed' | 'streaming';
  content_blocks: MessageContentBlock[];
  api_key_id?: number;
  model?: string;
  usage?: { input_tokens: number; output_tokens: number; is_estimated: boolean; calls?: number };
  metadata?: {
    action_id?: string;
    params?: Record<string, any>;
    pdf_map_results?: any[];
    pdf_progress?: MessagePdfProgressMeta;
    error?: Partial<StructuredErrorPayload>;
    [key: string]: any;
  } | null;
  created_at: string;
}

defineProps<{
  messages: ChatMessage[];
}>();

function getFileBlocks(msg: ChatMessage): MessageContentBlock[] {
  if (!msg.content_blocks) return [];
  return msg.content_blocks.filter(b => b.type === 'file');
}

// D-046：圖片區塊（只存 attachment_id，縮圖由 /api/attachments/{id}/content 取得）
function getImageBlocks(msg: ChatMessage): MessageContentBlock[] {
  if (!msg.content_blocks) return [];
  return msg.content_blocks.filter(b => b.type === 'image' && (b.attachment_id || b.preview_url));
}

function imageSrc(block: MessageContentBlock): string {
  // 樂觀顯示（尚未重新載入）時先用本機預覽
  if (typeof block.preview_url === 'string' && block.preview_url) return block.preview_url;
  return block.attachment_id ? attachmentContentUrl(block.attachment_id) : '';
}

function getMessageText(msg: ChatMessage): string {
  if (!msg.content_blocks || msg.content_blocks.length === 0) return '';
  return msg.content_blocks
    .filter(b => b.type !== 'file')
    .map(b => b.text || '')
    .filter(Boolean)
    .join('\n');
}

function getCompletedChunksCount(msg: ChatMessage): number {
  const meta = msg.metadata;
  if (!meta) return 0;
  if (typeof meta.pdf_progress?.completed_chunks === 'number') {
    return meta.pdf_progress.completed_chunks;
  }
  if (Array.isArray(meta.pdf_map_results)) {
    return meta.pdf_map_results.length;
  }
  return 0;
}

function getAbortedNote(msg: ChatMessage): string {
  const progress = msg.metadata?.pdf_progress;
  const completed = getCompletedChunksCount(msg);
  if (!progress && completed === 0) return '';
  const phaseStr = progress?.phase ? `${progress.phase} 階段` : '';
  const idx = progress?.index;
  const total = progress?.total ?? progress?.chunk_count;
  const posStr = idx != null && total != null ? `第 ${idx} / ${total} 塊` : '';
  const detail = [phaseStr, posStr].filter(Boolean).join('');
  return `已${detail ? `於 ${detail}` : ''}中止生成（已完成前 ${completed} 塊分析並保留於本則紀錄）。本系統不支援從中斷處續傳；若需完整結果，請重新送出執行。`;
}

function formatErrorPhase(err: Partial<StructuredErrorPayload>): string {
  if (!err.phase && err.index == null) return '未提供';
  const phase = formatMissingField(err.phase);
  return err.index != null ? `${phase}（第 ${err.index} 塊）` : phase;
}

function formatWindows(err: Partial<StructuredErrorPayload>): string {
  const windows = formatMissingField(err.suspected_windows);
  if (err.local_estimate && typeof err.local_estimate === 'object') {
    const entries = Object.entries(err.local_estimate).map(([k, v]) => `${k.toUpperCase()} ${v}`);
    if (entries.length > 0) {
      return `${windows}（本機估算：${entries.join(' / ')}）`;
    }
  }
  return windows;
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
          <span v-if="msg.status === 'streaming'" class="status-tag aborted"><Square :size="10" fill="currentColor" /> 生成中</span>
          <span v-if="msg.status === 'failed'" class="status-tag failed"><TriangleAlert :size="11" /> 生成失敗</span>
        </div>

        <!-- 附件 Chip 列表 (file 型別 content_block，絕不顯示伺服器路徑或全文) -->
        <div v-if="getFileBlocks(msg).length > 0" class="attachment-chips">
          <div
            v-for="(fileBlock, fIdx) in getFileBlocks(msg)"
            :key="fileBlock.attachment_id ?? fIdx"
            class="attachment-chip"
          >
            <FileText :size="14" class="chip-icon" />
            <div class="chip-info">
              <span class="chip-name">{{ fileBlock.filename || 'PDF 附件' }}</span>
              <span class="chip-meta">
                PDF 附件<template v-if="fileBlock.attachment_id"> ・ #{{ fileBlock.attachment_id }}</template><template v-if="fileBlock.page_count"> ・ {{ fileBlock.page_count }} 頁</template>
              </span>
            </div>
          </div>
        </div>

        <!-- D-046：圖片縮圖（點開看原圖） -->
        <div v-if="getImageBlocks(msg).length > 0" class="image-thumbs" data-testid="message-images">
          <a
            v-for="(imgBlock, iIdx) in getImageBlocks(msg)"
            :key="imgBlock.attachment_id ?? iIdx"
            class="image-thumb"
            :href="imageSrc(imgBlock)"
            target="_blank"
            rel="noopener"
            :title="imgBlock.filename || '圖片'"
          >
            <img :src="imageSrc(imgBlock)" :alt="imgBlock.filename || '圖片'" loading="lazy" />
          </a>
        </div>

        <!-- 中止說明 (保留已完成分塊進度與不可續傳提示) -->
        <div v-if="msg.status === 'aborted' && getAbortedNote(msg)" class="pdf-aborted-note" role="status">
          {{ getAbortedNote(msg) }}
        </div>

        <div v-if="getMessageText(msg)" class="message-body" v-html="renderMarkdown(getMessageText(msg))"></div>

        <!-- 失敗時的結構化錯誤完整顯示區塊 (硬性規範 #16：缺欄顯示「未提供」，不得整塊省略) -->
        <div v-if="msg.status === 'failed' && msg.metadata?.error" class="structured-error-card" role="alert">
          <div class="structured-error-title">
            <OctagonAlert :size="15" />
            <span>上游執行錯誤 — 請求失敗</span>
          </div>
          <dl class="structured-error-grid">
            <dt>狀態碼</dt>
            <dd>{{ msg.metadata.error.http_status != null ? `HTTP ${msg.metadata.error.http_status}` : '未提供' }}</dd>
            <dt>錯誤分類</dt>
            <dd>{{ formatMissingField(msg.metadata.error.code) }}</dd>
            <dt>供應商</dt>
            <dd>{{ formatMissingField(msg.metadata.error.provider) }}</dd>
            <dt>模型</dt>
            <dd>{{ formatMissingField(msg.metadata.error.model) }}</dd>
            <dt>金鑰別名</dt>
            <dd>{{ formatMissingField(msg.metadata.error.api_key_alias) }}</dd>
            <dt>失敗階段</dt>
            <dd>{{ formatErrorPhase(msg.metadata.error) }}</dd>
            <dt>說明</dt>
            <dd>{{ formatMissingField(msg.metadata.error.message) }}</dd>
            <dt>建議等待時間</dt>
            <dd>{{ msg.metadata.error.retry_after_seconds != null ? `${msg.metadata.error.retry_after_seconds} 秒` : '未提供' }}</dd>
            <dt>可能耗盡視窗</dt>
            <dd>{{ formatWindows(msg.metadata.error) }}</dd>
            <dt>已遮罩原始訊息</dt>
            <dd class="raw-msg">{{ formatMissingField(msg.metadata.error.upstream_message) }}</dd>
          </dl>
          <div v-if="getCompletedChunksCount(msg) > 0" class="failed-progress-note">
            第 1～{{ getCompletedChunksCount(msg) }} 塊的中間分析結果已保存於本則紀錄；不支援自動重試或續傳。
          </div>
        </div>

        <div v-if="msg.usage && msg.role === 'assistant'" class="message-footer">
          <span class="token-usage">
            Tokens: {{ msg.usage.is_estimated ? '~' : '' }}{{ msg.usage.input_tokens + msg.usage.output_tokens }}
            <span v-if="msg.usage.is_estimated" class="estimate-badge">(預估)</span>
            <span v-if="msg.usage.calls != null" class="calls-badge"> ・ 共 {{ msg.usage.calls }} 次呼叫</span>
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
  padding: 12px 0;
}

.message-row {
  display: flex;
  gap: 14px;
  max-width: 82%;
  animation: fadeIn 0.3s cubic-bezier(0.16, 1, 0.3, 1);
}

@keyframes fadeIn {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: translateY(0); }
}

/* 使用者：靠右氣泡 */
.message-row.user {
  align-self: flex-end;
  flex-direction: row-reverse;
}

/* AI：靠左氣泡 */
.message-row.assistant,
.message-row.system {
  align-self: flex-start;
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
  box-shadow: var(--t-shadow-card);
}

.message-row.user .message-avatar {
  color: var(--t-user-avatar-fg);
  background: var(--t-user-avatar-bg);
  border-color: var(--t-border);
}

.message-bubble {
  min-width: 0;
  background: var(--t-surface);
  border: 1px solid var(--t-border);
  border-radius: 18px 18px 18px 4px;
  padding: 14px 18px;
  box-shadow: var(--t-shadow-card);
  color: var(--t-text);
}

.message-row.user .message-bubble {
  background: var(--t-primary-grad);
  border: 1px solid rgba(255, 255, 255, 0.2);
  border-radius: 18px 18px 4px 18px;
  padding: 12px 18px;
  color: #ffffff;
  box-shadow: 0 12px 24px -8px var(--t-primary-shadow);
}

.message-row.aborted .message-bubble {
  border-left: 4px solid var(--t-warn-dot);
}

.message-row.failed .message-bubble {
  border-left: 4px solid #ef4444;
}

.message-header {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.76rem;
  color: var(--t-text-subtle);
  margin-bottom: 6px;
}

.message-row.user .message-header {
  color: rgba(255, 255, 255, 0.78);
  justify-content: flex-end;
}

.role-name {
  font-weight: 600;
}

.message-row.assistant .role-name {
  font-family: var(--font-mono);
  font-size: 0.74rem;
  color: var(--t-primary-text);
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
  background: var(--t-warn-bg);
  color: var(--t-warn-fg);
}

.status-tag.failed {
  background: var(--t-err-bg);
  color: var(--t-err-fg);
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
  color: var(--t-link);
  text-underline-offset: 3px;
}

.message-row.user .message-body :deep(a) {
  color: #ffffff;
}

.message-body :deep(blockquote) {
  margin: 10px 0;
  padding: 2px 14px;
  border-left: 3px solid var(--t-quote);
  color: var(--t-text-muted);
}

/* 程式碼區塊：兩種主題都維持深色，對比最清楚 */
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

.message-row.user .message-body :deep(code) {
  background: rgba(0, 0, 0, 0.22);
  color: #ffffff;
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

.message-footer {
  margin-top: 10px;
  font-size: 0.72rem;
  display: flex;
  justify-content: flex-start;
}

.token-usage {
  font-family: var(--font-mono);
  background: var(--t-surface-2);
  padding: 2px 10px;
  border-radius: 9999px;
  border: 1px solid var(--t-border);
  color: var(--t-text-muted);
}

.estimate-badge {
  color: var(--t-warn-fg);
  margin-left: 4px;
}

.calls-badge {
  color: var(--t-text-subtle);
}

.image-thumbs {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
}

.image-thumb {
  display: block;
  width: 120px;
  height: 120px;
  border-radius: 10px;
  overflow: hidden;
  border: 1px solid var(--t-border);
  background: var(--t-chip-bg);
}

.image-thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.attachment-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
}

.attachment-chip {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  border-radius: 10px;
  background: var(--t-chip-bg);
  color: var(--t-chip-fg);
  border: 1px solid var(--t-border);
  font-size: 0.8rem;
}

.message-row.user .attachment-chip {
  background: rgba(255, 255, 255, 0.16);
  color: #ffffff;
  border-color: rgba(255, 255, 255, 0.25);
}

.chip-info {
  display: flex;
  flex-direction: column;
  line-height: 1.3;
}

.chip-name {
  font-weight: 600;
}

.chip-meta {
  font-size: 0.7rem;
  opacity: 0.82;
}

.pdf-aborted-note {
  margin: 6px 0 8px;
  padding: 8px 12px;
  border-radius: 10px;
  background: var(--t-warn-bg);
  border: 1px solid var(--t-warn-border);
  color: var(--t-warn-fg);
  font-size: 0.82rem;
  line-height: 1.5;
}

.structured-error-card {
  margin-top: 8px;
  padding: 12px 14px;
  border-radius: 12px;
  background: var(--t-err-bg);
  border: 1px solid var(--t-err-border);
  color: var(--t-err-fg);
  font-size: 0.82rem;
}

.structured-error-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 700;
  margin-bottom: 8px;
}

.structured-error-grid {
  display: grid;
  grid-template-columns: 112px 1fr;
  gap: 4px 10px;
  margin: 0;
}

.structured-error-grid dt {
  font-weight: 600;
  opacity: 0.88;
}

.structured-error-grid dd {
  margin: 0;
  word-break: break-word;
}

.structured-error-grid dd.raw-msg {
  font-family: var(--font-mono);
  font-size: 0.76rem;
  padding: 4px 8px;
  border-radius: 6px;
  background: var(--t-code-bg);
  color: var(--t-code-fg);
}

.failed-progress-note {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--t-err-border);
  font-size: 0.78rem;
}
</style>
