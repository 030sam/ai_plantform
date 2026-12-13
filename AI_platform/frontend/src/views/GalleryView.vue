<script setup lang="ts">
import { ref, onMounted, watch } from 'vue';
import { Trash2, RefreshCw } from 'lucide-vue-next';
import { attachmentContentUrl, deleteAttachment, AttachmentApiError } from '../api/attachments';
import { listGalleryImages, type GalleryItem, type GallerySource } from '../api/imageGeneration';

/**
 * 圖片庫（第三階段模組 E，D-049）
 * - 預設只列生成的圖片，可切換「上傳的圖片」或「全部」，也可以只看某個對話。
 * - 刪除圖片只刪這張（檔案與附件紀錄）；對話裡的那則訊息會顯示「圖片已刪除」。
 * - 刪除對話時，該對話的圖片會一起刪除（後端處理）。
 */
const PAGE_SIZE = 60;

interface ConversationOption {
  id: number;
  title: string;
}

const source = ref<GallerySource>('generated');
const conversationId = ref<number | null>(null);
const conversations = ref<ConversationOption[]>([]);
const items = ref<GalleryItem[]>([]);
const total = ref(0);
const loading = ref(false);
const errorText = ref('');
const confirmDeleteId = ref<number | null>(null);
const deletingId = ref<number | null>(null);

async function loadConversations() {
  try {
    const res = await fetch('/api/conversations');
    if (res.ok) {
      const list = await res.json();
      conversations.value = Array.isArray(list) ? list.map((c: any) => ({ id: c.id, title: c.title })) : [];
    }
  } catch {
    conversations.value = [];
  }
}

async function loadImages(append = false) {
  loading.value = true;
  errorText.value = '';
  try {
    const page = await listGalleryImages({
      source: source.value,
      conversationId: conversationId.value,
      limit: PAGE_SIZE,
      offset: append ? items.value.length : 0,
    });
    items.value = append ? [...items.value, ...page.items] : page.items;
    total.value = page.total;
  } catch (err: any) {
    errorText.value = err instanceof AttachmentApiError ? err.friendlyMessage : '圖片庫載入失敗';
  } finally {
    loading.value = false;
  }
}

async function onDelete(item: GalleryItem) {
  if (confirmDeleteId.value !== item.attachment_id) {
    confirmDeleteId.value = item.attachment_id;
    return;
  }
  deletingId.value = item.attachment_id;
  errorText.value = '';
  try {
    await deleteAttachment(item.attachment_id);
    items.value = items.value.filter((i) => i.attachment_id !== item.attachment_id);
    total.value = Math.max(0, total.value - 1);
  } catch (err: any) {
    errorText.value = err instanceof AttachmentApiError ? err.friendlyMessage : '刪除失敗';
  } finally {
    deletingId.value = null;
    confirmDeleteId.value = null;
  }
}

function formatTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleString('zh-TW', { hour12: false });
}

function formatSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

watch([source, conversationId], () => {
  confirmDeleteId.value = null;
  void loadImages(false);
});

onMounted(() => {
  void loadConversations();
  void loadImages(false);
});
</script>

<template>
  <div class="gallery-page">
    <header class="page-header">
      <div>
        <h2>圖片庫</h2>
        <p class="subtitle">生成的圖片存在本機；刪除對話時，該對話的圖片會一起刪除</p>
      </div>
      <div class="filters">
        <select v-model="source" data-testid="gallery-source">
          <option value="generated">生成的圖片</option>
          <option value="upload">上傳的圖片</option>
          <option value="all">全部</option>
        </select>
        <select v-model="conversationId" data-testid="gallery-conversation">
          <option :value="null">所有對話</option>
          <option v-for="c in conversations" :key="c.id" :value="c.id">{{ c.title }}</option>
        </select>
        <button type="button" class="icon-btn" title="重新整理" :disabled="loading" @click="loadImages(false)">
          <RefreshCw :size="15" />
        </button>
      </div>
    </header>

    <div v-if="errorText" class="error-msg" role="alert" data-testid="gallery-error">{{ errorText }}</div>

    <div v-if="!loading && items.length === 0 && !errorText" class="state-msg" data-testid="gallery-empty">
      <template v-if="source === 'generated'">還沒有生成的圖片。在對話室按「生圖」開始。</template>
      <template v-else>沒有符合條件的圖片。</template>
    </div>

    <div class="gallery-grid">
      <figure v-for="item in items" :key="item.attachment_id" class="gallery-card" data-testid="gallery-item">
        <a :href="attachmentContentUrl(item.attachment_id)" target="_blank" rel="noopener" class="thumb">
          <img :src="attachmentContentUrl(item.attachment_id)" :alt="item.prompt || item.filename" loading="lazy" />
        </a>
        <figcaption>
          <p class="prompt" :title="item.prompt || item.filename">{{ item.prompt || item.filename }}</p>
          <p class="meta">
            <span class="pill">{{ item.source === 'generated' ? '生成' : '上傳' }}</span>
            {{ item.conversation_title || `對話 #${item.conversation_id}` }}
          </p>
          <p class="meta">{{ formatTime(item.created_at) }}・{{ formatSize(item.file_size_bytes) }}</p>
          <button
            type="button"
            :class="['delete-btn', { confirm: confirmDeleteId === item.attachment_id }]"
            data-testid="gallery-delete"
            :disabled="deletingId === item.attachment_id"
            @click="onDelete(item)"
          >
            <Trash2 :size="13" />
            {{ confirmDeleteId === item.attachment_id ? '再按一次確定刪除' : '刪除' }}
          </button>
        </figcaption>
      </figure>
    </div>

    <div class="footer">
      <span v-if="loading" class="state-msg">載入中…</span>
      <button
        v-else-if="items.length < total"
        type="button"
        class="more-btn"
        data-testid="gallery-more"
        @click="loadImages(true)"
      >
        載入更多（還有 {{ total - items.length }} 張）
      </button>
    </div>
  </div>
</template>

<style scoped>
.gallery-page {
  padding: 32px 40px;
  max-width: 1200px;
  margin: 0 auto;
}

.page-header {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: flex-end;
  gap: 16px;
  margin-bottom: 24px;
}

.page-header h2 {
  font-size: 1.5rem;
  font-weight: 700;
  color: var(--t-text);
}

.subtitle {
  color: var(--color-text-muted);
  font-size: 0.88rem;
  margin-top: 4px;
}

.filters {
  display: flex;
  gap: 8px;
  align-items: center;
}

.filters select {
  background: var(--color-bg-input);
  color: var(--color-text-main);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  padding: 6px 10px;
  font-family: inherit;
  font-size: 0.85rem;
  max-width: 220px;
}

.icon-btn,
.more-btn,
.delete-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  background: var(--color-bg-card);
  color: var(--color-text-muted);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  padding: 6px 10px;
  font-family: inherit;
  font-size: 0.8rem;
  cursor: pointer;
}

.icon-btn:hover:not(:disabled),
.more-btn:hover {
  border-color: var(--color-border-hover);
  color: var(--color-text-main);
}

.delete-btn {
  margin-top: 6px;
  padding: 3px 8px;
  font-size: 0.75rem;
}

.delete-btn.confirm {
  border-color: var(--color-error);
  color: var(--color-error);
}

.error-msg {
  margin-bottom: 16px;
  padding: 10px 14px;
  border-radius: var(--radius-md);
  background: var(--t-err-bg);
  color: var(--t-err-fg);
  font-size: 0.85rem;
}

.state-msg {
  color: var(--color-text-muted);
  font-size: 0.9rem;
}

.gallery-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 16px;
}

.gallery-card {
  background: var(--color-bg-card);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.thumb {
  display: block;
  aspect-ratio: 1 / 1;
  background: var(--color-bg-input);
}

.thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

figcaption {
  padding: 10px 12px 12px;
}

.prompt {
  color: var(--color-text-main);
  font-size: 0.85rem;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.meta {
  color: var(--color-text-subtle);
  font-size: 0.75rem;
  margin-top: 2px;
}

.pill {
  display: inline-block;
  padding: 0 6px;
  margin-right: 4px;
  border-radius: 6px;
  background: var(--color-primary-subtle);
  color: var(--color-primary-hover);
}

.footer {
  margin-top: 20px;
  display: flex;
  justify-content: center;
}

@media (max-width: 640px) {
  .gallery-page {
    padding: 20px 16px;
  }
}
</style>
