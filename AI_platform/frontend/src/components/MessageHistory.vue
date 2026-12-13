<script setup lang="ts">
import { computed, ref } from 'vue';
import { User, Sparkles, Square, TriangleAlert, FileText, OctagonAlert, Pencil, RotateCcw, Check, Timer } from 'lucide-vue-next';
import { renderMarkdown } from '../utils/markdown';
import { attachmentContentUrl, formatMissingField, type StructuredErrorPayload } from '../api/attachments';
import { buildDisplayItems, answerLabels, isUsableAnswer, isPdfAnswer, hasFileBlock, isImageGenMessage } from '../utils/answerGroups';
import { isSafeSourceUrl, type WebSearchSource } from '../api/webSearch';
import ReasoningPanel from './ReasoningPanel.vue';
import { retrievalPageRanges, formatPageRanges } from '../utils/retrievalCitations';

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
  usage?: { input_tokens: number; output_tokens: number; is_estimated: boolean; calls?: number; duration_ms?: number };
  /** D-048：同一個問題有多份回答時，這份是不是後續對話會用的那一份（後端計算） */
  is_context_answer?: boolean | null;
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

const props = withDefaults(
  defineProps<{
    messages: ChatMessage[];
    /** 正在產生回覆、預估或上傳中：隱藏編輯／重新生成等按鈕 */
    busy?: boolean;
    /** D-048：正在編輯的使用者訊息 id 與草稿（由 ChatView 保管，送出失敗時草稿不會不見） */
    editingId?: number | null;
    editDraft?: string;
  }>(),
  { busy: false, editingId: null, editDraft: '' }
);

const emit = defineEmits<{
  (e: 'start-edit', msg: ChatMessage): void;
  (e: 'cancel-edit'): void;
  (e: 'update:editDraft', text: string): void;
  (e: 'submit-edit', msg: ChatMessage, text: string): void;
  (e: 'regenerate', msg: ChatMessage): void;
  (e: 'use-as-context', msg: ChatMessage): void;
}>();

interface RowGroup {
  key: string;
  msgs: ChatMessage[];
  multi: boolean;
  labels: Record<number, string>;
  contextAnswerId: number | null;
  isLatestAnswers: boolean;
  pdf: boolean;
}

// D-048：同一個問題的多份回答併成一組並排顯示；其他訊息照舊一則一列
const rowGroups = computed<RowGroup[]>(() => {
  const items = buildDisplayItems(props.messages);
  const lastIdx = items.length - 1;
  return items.map((item, idx) => {
    if (item.kind === 'message') {
      return { key: `m${item.msg.id}`, msgs: [item.msg], multi: false, labels: {}, contextAnswerId: null, isLatestAnswers: false, pdf: false };
    }
    const g = item.group;
    const prev = idx > 0 ? items[idx - 1] : null;
    const question = prev && prev.kind === 'message' && prev.msg.role === 'user' ? prev.msg : null;
    return {
      key: `g${g.rootId}`,
      msgs: g.answers,
      multi: g.answers.length > 1,
      labels: answerLabels(g.answers),
      contextAnswerId: g.contextAnswerId,
      isLatestAnswers: idx === lastIdx,
      pdf: g.answers.some(isPdfAnswer) || (question ? hasFileBlock(question) : false),
    };
  });
});

/** D-051：生成耗時，例如「0.8 秒」「12.3 秒」「1 分 05 秒」；舊訊息沒有記錄時回傳空字串 */
function formatDuration(msg: ChatMessage): string {
  const ms = msg.usage?.duration_ms;
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return '';
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} 秒`;
  const totalSec = Math.round(ms / 1000);
  return `${Math.floor(totalSec / 60)} 分 ${String(totalSec % 60).padStart(2, '0')} 秒`;
}

function roleName(group: RowGroup, msg: ChatMessage): string {
  if (msg.role === 'user') return '您';
  return group.labels[msg.id] || msg.model || 'AI 助手';
}

function canEdit(msg: ChatMessage): boolean {
  return !props.busy && msg.role === 'user' && msg.status === 'completed' && !hasFileBlock(msg) && !isImageGenMessage(msg);
}

function canRegenerate(group: RowGroup, msg: ChatMessage): boolean {
  // D-051：最新一輪「後續用的那份」回答的重新生成按鈕放在回答下方的快捷欄；
  // 同一題有多份回答時，其他份仍在自己的卡片上（才能選要重新生成哪一份）
  return (
    !props.busy &&
    group.multi &&
    group.contextAnswerId !== msg.id &&
    msg.role === 'assistant' &&
    group.isLatestAnswers &&
    !group.pdf &&
    !isImageGenMessage(msg) &&
    msg.status !== 'streaming'
  );
}

function canUseAsContext(group: RowGroup, msg: ChatMessage): boolean {
  return !props.busy && group.multi && group.contextAnswerId !== msg.id && isUsableAnswer(msg);
}

/** 編輯時會從畫面移除的訊息數（這則之後的全部） */
function followingCount(msg: ChatMessage): number {
  const idx = props.messages.findIndex((m) => m.id === msg.id);
  return idx >= 0 ? props.messages.length - idx - 1 : 0;
}

function onSubmitEdit(msg: ChatMessage) {
  const text = props.editDraft.trim();
  if (!text && getImageBlocks(msg).length === 0) return;
  emit('submit-edit', msg, text);
}

function getFileBlocks(msg: ChatMessage): MessageContentBlock[] {
  if (!msg.content_blocks) return [];
  return msg.content_blocks.filter(b => b.type === 'file');
}

// D-046：圖片區塊（只存 attachment_id，縮圖由 /api/attachments/{id}/content 取得）
function getImageBlocks(msg: ChatMessage): MessageContentBlock[] {
  if (!msg.content_blocks) return [];
  return msg.content_blocks.filter(b => b.type === 'image' && (b.attachment_id || b.preview_url));
}

// D-049：圖片被刪除（例如在圖片庫刪掉）或讀不到時，改顯示文字說明
const brokenImageIds = ref<Set<number>>(new Set());
function onImageError(block: MessageContentBlock) {
  if (typeof block.attachment_id !== 'number') return;
  const next = new Set(brokenImageIds.value);
  next.add(block.attachment_id);
  brokenImageIds.value = next;
}
function isBrokenImage(block: MessageContentBlock): boolean {
  return typeof block.attachment_id === 'number' && brokenImageIds.value.has(block.attachment_id);
}

/** D-052：回答的思考過程（存在 metadata.reasoning.text） */
function reasoningText(msg: ChatMessage): string {
  const t = msg.metadata?.reasoning?.text;
  return typeof t === 'string' ? t : '';
}

/** D-050：這則訊息有沒有先搜尋網頁、搜尋關鍵字 */
function webSearchQuery(msg: ChatMessage): string {
  const q = msg.metadata?.web_search?.query;
  return typeof q === 'string' ? q : '';
}

function hasWebSearch(msg: ChatMessage): boolean {
  return !!msg.metadata?.web_search;
}

/** D-053：送到 Tavily 的關鍵字，以及是不是模型整理的 */
function webSearchQueryLine(msg: ChatMessage): string {
  const q = webSearchQuery(msg);
  if (!q) return '';
  const source = msg.metadata?.web_search?.query_source;
  if (source === 'model') return `搜尋關鍵字（模型整理）：${q}`;
  if (source === 'original') return `搜尋關鍵字（模型沒給出關鍵字，改用原文字）：${q}`;
  return `搜尋關鍵字：${q}`;
}

/** D-050：回答的網頁來源（只顯示 http(s) 連結） */
function webSearchSources(msg: ChatMessage): WebSearchSource[] {
  const list = msg.metadata?.web_search?.sources;
  if (!Array.isArray(list)) return [];
  return list.filter(
    (s: any): s is WebSearchSource => !!s && typeof s.index === 'number' && isSafeSourceUrl(s.url)
  );
}

function hostOf(url: string): string {
  try {
    return new URL(url).hostname;
  } catch {
    return '';
  }
}

/** D-063（D-041 後續）：長文件問答送給模型的段落頁碼，例如「第 3–5、12 頁」 */
function retrievalCitationText(msg: ChatMessage): string {
  if (msg.role !== 'assistant' || msg.status === 'streaming') return '';
  return formatPageRanges(retrievalPageRanges(msg.metadata?.retrieval));
}

/** D-049：生圖的使用者訊息標示尺寸 */
function imageGenSize(msg: ChatMessage): string {
  const size = msg.metadata?.image_generation?.size;
  return typeof size === 'string' ? size : '';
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
      v-for="group in rowGroups"
      :key="group.key"
      :class="['row-group', { 'answer-group': group.multi }]"
      :data-testid="group.multi ? 'answer-group' : undefined"
    >
    <div
      v-for="msg in group.msgs"
      :key="msg.id"
      :class="['message-row', msg.role, msg.status, { 'in-group': group.multi }]"
      :data-testid="msg.role === 'assistant' ? 'answer-card' : undefined"
    >
      <div class="message-avatar">
        <User v-if="msg.role === 'user'" :size="17" />
        <Sparkles v-else :size="17" />
      </div>

      <div class="message-bubble">
        <div class="message-header">
          <span class="role-name" data-testid="role-name">{{ roleName(group, msg) }}</span>
          <span
            v-if="group.multi && msg.role === 'assistant' && group.contextAnswerId === msg.id"
            class="status-tag context"
            data-testid="context-tag"
            title="之後繼續聊天時，模型會看到這一份回答"
          ><Check :size="11" /> 後續用這份</span>
          <span v-if="msg.status === 'aborted'" class="status-tag aborted"><Square :size="10" fill="currentColor" /> 已中止</span>
          <span v-if="msg.status === 'streaming'" class="status-tag aborted"><Square :size="10" fill="currentColor" /> 生成中</span>
          <span v-if="msg.status === 'failed'" class="status-tag failed"><TriangleAlert :size="11" /> 生成失敗</span>
          <span
            v-if="msg.role === 'user' && isImageGenMessage(msg)"
            class="status-tag context"
            data-testid="image-gen-tag"
            title="這則是生圖的提示詞"
          >生圖<template v-if="imageGenSize(msg)">・{{ imageGenSize(msg) }}</template></span>
          <span
            v-if="msg.role === 'user' && hasWebSearch(msg)"
            class="status-tag web-search"
            data-testid="web-search-tag"
            :title="`搜尋關鍵字：${webSearchQuery(msg)}`"
          >已搜尋網頁</span>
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
        <div
          v-if="getImageBlocks(msg).length > 0"
          :class="['image-thumbs', { generated: msg.role === 'assistant' && isImageGenMessage(msg) }]"
          data-testid="message-images"
        >
          <template v-for="(imgBlock, iIdx) in getImageBlocks(msg)" :key="imgBlock.attachment_id ?? iIdx">
            <span v-if="isBrokenImage(imgBlock)" class="image-thumb broken" data-testid="image-missing">
              圖片已刪除或無法讀取
            </span>
            <a
              v-else
              class="image-thumb"
              :href="imageSrc(imgBlock)"
              target="_blank"
              rel="noopener"
              :title="imgBlock.filename || '圖片'"
            >
              <img :src="imageSrc(imgBlock)" :alt="imgBlock.filename || '圖片'" loading="lazy" @error="onImageError(imgBlock)" />
            </a>
          </template>
        </div>

        <!-- 中止說明 (保留已完成分塊進度與不可續傳提示) -->
        <div v-if="msg.status === 'aborted' && getAbortedNote(msg)" class="pdf-aborted-note" role="status">
          {{ getAbortedNote(msg) }}
        </div>

        <!-- D-052：思考過程（預設收起，點一下展開） -->
        <ReasoningPanel
          v-if="msg.role === 'assistant' && reasoningText(msg)"
          :text="reasoningText(msg)"
          :duration-ms="msg.metadata?.reasoning?.duration_ms ?? null"
          :truncated="!!msg.metadata?.reasoning?.truncated"
        />

        <!-- D-048：編輯使用者訊息（圖片保留，只改文字） -->
        <div v-if="editingId === msg.id" class="edit-box" data-testid="edit-box">
          <textarea
            class="edit-textarea"
            data-testid="edit-textarea"
            :value="editDraft"
            rows="3"
            @input="emit('update:editDraft', ($event.target as HTMLTextAreaElement).value)"
          ></textarea>
          <p class="edit-note" data-testid="edit-note">
            儲存後會用右下角目前選的模型重新回答。<template v-if="hasWebSearch(msg)">這則問題有搜尋網頁，重新送出會用新的文字再搜尋一次（多用一次 Tavily 額度）。</template><template v-if="followingCount(msg) > 0">這則訊息之後的 {{ followingCount(msg) }} 則訊息會從畫面移除（資料庫保留），不再送給模型。</template>
          </p>
          <div class="edit-actions">
            <button type="button" class="edit-cancel" data-testid="edit-cancel" @click="emit('cancel-edit')">取消</button>
            <button
              type="button"
              class="edit-save"
              data-testid="edit-save"
              :disabled="busy || (!editDraft.trim() && getImageBlocks(msg).length === 0)"
              @click="onSubmitEdit(msg)"
            >儲存並重新送出</button>
          </div>
        </div>
        <div v-else-if="getMessageText(msg)" class="message-body" v-html="renderMarkdown(getMessageText(msg))"></div>

        <!-- D-063（D-041 後續）：長文件問答的引用頁碼（只有頁碼，不含原文，#22） -->
        <div v-if="retrievalCitationText(msg)" class="pdf-citations" data-testid="message-citations">
          <span class="pdf-citations-title">引用頁碼</span>
          <span class="pdf-citations-pages" data-testid="message-citation-pages">{{ retrievalCitationText(msg) }}</span>
          <span class="pdf-citations-note">（回答所依據的文件段落，可打開原檔核對）</span>
        </div>

        <!-- D-050：網頁搜尋的來源（只有編號、標題、網址；新分頁開啟） -->
        <div v-if="msg.role === 'assistant' && webSearchSources(msg).length > 0" class="web-sources" data-testid="message-sources">
          <span class="web-sources-title">來源（Tavily 網頁搜尋）</span>
          <ol>
            <li v-for="src in webSearchSources(msg)" :key="src.index">
              <span class="src-index">[{{ src.index }}]</span>
              <a :href="src.url" target="_blank" rel="noopener noreferrer nofollow" :title="src.url">{{ src.title || src.url }}</a>
              <span class="src-host">{{ hostOf(src.url) }}</span>
            </li>
          </ol>
          <div v-if="webSearchQueryLine(msg)" class="web-search-query" data-testid="message-search-query">{{ webSearchQueryLine(msg) }}</div>
        </div>
        <div
          v-else-if="msg.role === 'assistant' && hasWebSearch(msg) && msg.status !== 'streaming'"
          class="web-sources empty"
          data-testid="message-sources-empty"
        >這次搜尋沒有找到結果，回答沒有網頁來源。<div v-if="webSearchQueryLine(msg)" class="web-search-query" data-testid="message-search-query">{{ webSearchQueryLine(msg) }}</div></div>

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
          <span
            v-if="formatDuration(msg)"
            class="duration-badge"
            data-testid="message-duration"
            :title="msg.status === 'completed' ? '這則回答從呼叫模型到結束花的時間' : '到停止為止花的時間'"
          >
            <Timer :size="12" /> 生成 {{ formatDuration(msg) }}
          </span>
        </div>

        <!-- D-048：訊息動作 -->
        <div
          v-if="editingId !== msg.id && (canEdit(msg) || canRegenerate(group, msg) || canUseAsContext(group, msg))"
          class="message-actions"
        >
          <button v-if="canEdit(msg)" type="button" class="msg-action-btn" data-testid="edit-btn" title="編輯這則訊息後重新送出" @click="emit('start-edit', msg)">
            <Pencil :size="12" /> 編輯
          </button>
          <button
            v-if="canRegenerate(group, msg)"
            type="button"
            class="msg-action-btn"
            data-testid="regenerate-btn"
            :title="`用 ${msg.model || '同一個模型'} 重新回答，取代這一份（舊的從畫面移除、資料庫保留）`"
            @click="emit('regenerate', msg)"
          >
            <RotateCcw :size="12" /> 重新生成
          </button>
          <button
            v-if="canUseAsContext(group, msg)"
            type="button"
            class="msg-action-btn"
            data-testid="use-as-context-btn"
            title="之後繼續聊天時，改讓模型看到這一份回答"
            @click="emit('use-as-context', msg)"
          >
            <Check :size="12" /> 後續用這份
          </button>
        </div>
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
  border-left: 4px solid var(--t-danger);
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

.duration-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-left: 6px;
  font-family: var(--font-mono);
  background: var(--t-surface-2);
  padding: 2px 10px;
  border-radius: 9999px;
  border: 1px solid var(--t-border);
  color: var(--t-text-muted);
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

/* D-049：生成的圖片顯示大一點、不裁切 */
.image-thumbs.generated .image-thumb {
  width: min(360px, 100%);
  height: auto;
}

.image-thumbs.generated .image-thumb img {
  height: auto;
  object-fit: contain;
}

.image-thumb.broken {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 8px;
  font-size: 12px;
  text-align: center;
  color: var(--t-text-subtle);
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
/* D-048：一般訊息的外層不影響排版；同一個問題的多份回答並排（窄螢幕自動換成上下） */
.row-group {
  display: contents;
}

.row-group.answer-group {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 12px;
  align-items: start;
  width: 100%;
}

.message-row.in-group {
  max-width: 100%;
  min-width: 0;
}

.message-row.in-group .message-avatar {
  display: none;
}

.message-row.in-group .message-bubble {
  width: 100%;
  box-sizing: border-box;
}

.status-tag.context {
  color: var(--t-ok-fg);
  background: var(--t-ok-bg);
}

/* D-050：「已搜尋網頁」只用文字，不加底色（PO 2026-12-05） */
.status-tag.web-search {
  color: var(--t-text-subtle);
  background: none;
  padding-left: 0;
  padding-right: 0;
}

.message-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}

.msg-action-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 9px;
  border-radius: 999px;
  border: 1px solid var(--t-border);
  background: transparent;
  color: inherit;
  opacity: 0.75;
  font-family: inherit;
  font-size: 0.74rem;
  cursor: pointer;
}

.msg-action-btn:hover {
  opacity: 1;
  border-color: var(--t-border-accent);
}

.message-row.user .msg-action-btn {
  border-color: rgba(255, 255, 255, 0.45);
}

.edit-box {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: min(520px, 70vw);
}

.edit-textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 8px 10px;
  border-radius: 10px;
  border: 1px solid rgba(255, 255, 255, 0.5);
  background: var(--t-bg);
  color: var(--t-text);
  font-family: inherit;
  font-size: 0.9rem;
  resize: vertical;
}

.edit-note {
  margin: 0;
  font-size: 0.75rem;
  opacity: 0.9;
}

.edit-actions {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
}

.edit-cancel,
.edit-save {
  padding: 4px 12px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.5);
  background: transparent;
  color: inherit;
  font-family: inherit;
  font-size: 0.8rem;
  cursor: pointer;
}

.edit-save {
  background: #ffffff;
  color: #1f2937;
}

.edit-save:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* D-063：長文件問答引用頁碼 */
.pdf-citations {
  margin-top: 8px;
  padding: 6px 10px;
  border-radius: 10px;
  border: 1px solid var(--t-border);
  background: var(--t-surface-2);
  font-size: 0.78rem;
  color: var(--t-text-muted);
  display: flex;
  flex-wrap: wrap;
  gap: 4px 8px;
  align-items: baseline;
}

.pdf-citations-title {
  font-weight: 600;
}

.pdf-citations-pages {
  color: var(--t-text);
}

.pdf-citations-note {
  color: var(--t-text-subtle);
}

/* D-050：網頁搜尋來源 */
.web-sources {
  margin-top: 8px;
  padding: 8px 10px;
  border-radius: 10px;
  border: 1px solid var(--t-border);
  background: var(--t-surface-2);
  font-size: 0.78rem;
  color: var(--t-text-muted);
}

.web-sources.empty {
  color: var(--t-text-subtle);
}

.web-search-query {
  margin-top: 4px;
  color: var(--t-text-subtle);
  word-break: break-word;
}

.web-sources-title {
  display: block;
  margin-bottom: 4px;
  font-weight: 600;
}

.web-sources ol {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.web-sources li {
  display: flex;
  gap: 6px;
  align-items: baseline;
  min-width: 0;
}

.web-sources a {
  color: var(--t-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}

.src-index,
.src-host {
  flex-shrink: 0;
  color: var(--t-text-subtle);
}
</style>
